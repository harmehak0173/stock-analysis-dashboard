"""Live news for the main page (added 2026-11-27): headlines on the top US and Canadian stocks within seconds.

Sources
  - US, plus the big Canadian companies that also trade in New York: Alpaca's real-time news stream, which carries
    Alpaca's news feed (wss://stream.data.alpaca.markets/v1beta1/news). Headlines arrive within seconds. At start-up and
    after a dropped connection the gap is filled from Alpaca's news archive.
  - Canada: Cision's Canadian newswire (newswire.ca) RSS feed, read every 30 s on weekdays 7 am - 7 pm ET and every
    2 minutes otherwise, while the dashboard is open. Most TSX-listed companies publish their releases there;
    tickers come from the release text, e.g. "(TSX: RY) (NYSE: RY)".

"Top stocks" = S&P 100 + Nasdaq-100 + S&P/TSX 60 (member lists from Wikipedia, refreshed weekly) + the watchlist
+ the day's biggest movers on the main page. Change on each ticker: US = Alpaca's real-time IEX price vs the
previous close; Canadian listings = Yahoo.
"""

from __future__ import annotations

import asyncio
import html
import io
import json
import re
import threading
import time
import xml.etree.ElementTree as ET
from collections import deque
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from .crypto import COINS, change_24h
from .morenews import publisher

NY = ZoneInfo("America/New_York")
WS_URL = "wss://stream.data.alpaca.markets/v1beta1/news"
DATA = "https://data.alpaca.markets"
CISION = "https://www.newswire.ca/rss/news-releases-list.rss"
WIKI = {"sp100": "https://en.wikipedia.org/wiki/S%26P_100",
        "ndx": "https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies",
        "tsx60": "https://en.wikipedia.org/wiki/S%26P/TSX_60"}
WIKI_UA = {"User-Agent": "StockAnalysisDashboard/1.0 (local stock analysis dashboard)"}
RSS_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) StockAnalysisDashboard/1.0"}
KEEP = 3000                                                   # headlines kept in memory (about a day)

# S&P/TSX 60 members whose shares also trade in New York under a different symbol (TSX -> US), and members that
# use the same symbol in both places. Checked against Alpaca's list of US-listed securities at start-up.
US_OF_TSX = {"ABX": "B", "CCO": "CCJ", "CNR": "CNI", "GIB.A": "GIB", "K": "KGC", "MG": "MGA", "PPL": "PBA",
             "RCI.B": "RCI", "T": "TU", "TECK.B": "TECK", "BIP.UN": "BIP"}
SAME_IN_US = {"AEM", "BMO", "BNS", "BCE", "BAM", "BN", "CAE", "CM", "CNQ", "CP", "CLS", "CVE", "ENB", "FSV", "FTS",
              "FNV", "GIL", "IMO", "MFC", "NTR", "OTEX", "QSR", "RY", "SHOP", "SLF", "SU", "TRP", "TRI", "TD", "WCN",
              "WPM"}
TSX60_FALLBACK = ("AEM ATD BMO BNS ABX BCE BAM BN BIP.UN CAE CCO CM CNR CNQ CP CTC.A CCL.B CLS CVE GIB.A CSU DOL EMA "
                  "ENB FFH FM FSV FTS FNV WN GIL H IMO IFC K L MG MFC MRU NA NTR OTEX PPL POW QSR RCI.B RY SAP SHOP "
                  "SLF SU TRP TECK.B T TRI TD TOU WCN WPM WSP").split()

# Exchange tags in press releases: "(TSX: RY)", "(TSXV: VIPR)", "(NYSE American: NEWP)". OTC tags are ignored.
EXCH = (r"TSX Venture Exchange|TSX Venture|TSX-V|TSXV|TSX|CSE|Cboe Canada|NEO Exchange|NEO|NYSE American|NYSE Arca|"
        r"NYSE|NASDAQ|Nasdaq")
TICK = re.compile(r"\b(" + EXCH + r")\s*:\s*([A-Z][A-Z0-9]{0,6}(?:\.[A-Z]{1,2})?)\b")
CA_EX = {"TSX": "TSX", "TSX Venture Exchange": "TSXV", "TSX Venture": "TSXV", "TSX-V": "TSXV", "TSXV": "TSXV",
         "CSE": "CSE", "Cboe Canada": "NEO", "NEO Exchange": "NEO", "NEO": "NEO"}
YAHOO_SUFFIX = {"TSX": ".TO", "TSXV": ".V", "CSE": ".CN", "NEO": ".NE"}
CA_KEY = (".TO", ".V", ".CN", ".NE")                          # quote keys ending in these are Canadian listings (Yahoo)
TSX_CLASS = re.compile(r"^[A-Z]{1,5}\.(?:A|B|UN|U|PR\.[A-Z])$")  # the feed sometimes tags TSX share classes: RCI.A, BEP.UN


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _first_word(name: str) -> str:
    w = re.sub(r"[^a-z0-9 ]", " ", (name or "").lower()).split()
    w = [x for x in w if x not in ("the", "inc", "corp", "corporation", "ltd", "limited", "co")]
    return w[0] if w else ""


def yahoo_symbol(ex: str, sym: str) -> str:
    return sym.replace(".", "-") + YAHOO_SUFFIX.get(ex, ".TO")


# ----------------------------------------------------------------------------- which stocks count as "top"
class Universe:
    def __init__(self, store: Path, us_names: Callable[[], dict]):
        self.file = store / "live_universe.json"
        self.us_names = us_names
        self.us_top: set[str] = set()
        self.tsx: dict[str, str] = {}                          # TSX symbol -> company name
        self.us_of: dict[str, str] = {}                        # TSX symbol -> US symbol (interlisted)
        self.ca_us: set[str] = set()                           # US symbols of S&P/TSX 60 companies
        self.note = "loading"

    def _wiki(self, key: str, col: str) -> pd.DataFrame:
        r = requests.get(WIKI[key], headers=WIKI_UA, timeout=30)
        r.raise_for_status()
        for t in pd.read_html(io.StringIO(r.text), keep_default_na=False):   # keep_default_na: "NA" is National Bank
            if col in [str(c) for c in t.columns] and len(t) >= 50:
                return t
        raise ValueError(f"no member table on {WIKI[key]}")

    def load(self) -> None:
        js = {}
        try:
            js = json.loads(self.file.read_text(encoding="utf-8"))
        except Exception:
            pass
        fresh = js.get("date") and (datetime.now(NY).date() - datetime.fromisoformat(js["date"]).date()).days < 7
        if not fresh:
            try:
                sp = self._wiki("sp100", "Symbol")["Symbol"]
                nd = self._wiki("ndx", "Ticker")["Ticker"]
                tx = self._wiki("tsx60", "Symbol")
                js = {"date": datetime.now(NY).date().isoformat(),
                      "us_top": sorted({str(s).strip().replace(" ", "") for s in list(sp) + list(nd) if str(s).strip()}),
                      "tsx60": {str(r["Symbol"]).strip(): str(r["Company"]).strip() for _, r in tx.iterrows()
                                if str(r["Symbol"]).strip()}}
                self.file.parent.mkdir(parents=True, exist_ok=True)
                self.file.write_text(json.dumps(js), encoding="utf-8")
            except Exception as exc:                           # keep an older copy, else a built-in list
                if not js:
                    js = {"date": None, "us_top": [], "tsx60": {s: "" for s in TSX60_FALLBACK}}
                self.note = f"member lists not refreshed ({type(exc).__name__})"
        names = self.us_names() or {}
        self.us_top = {s for s in js.get("us_top", []) if s in names} or set(js.get("us_top", []))
        self.tsx = dict(js.get("tsx60", {}))
        us_of = {}
        for s, nm in self.tsx.items():
            u = US_OF_TSX.get(s) or (s if s in SAME_IN_US else None)
            if u is None and s in names and _first_word(names[s].get("name", "")) == _first_word(nm):
                u = s                                          # a new member listed in New York under its TSX symbol
            if u and (not names or u in names):
                us_of[s] = u
        self.us_of, self.ca_us = us_of, set(us_of.values())
        if self.note == "loading":
            self.note = "ok"


# ----------------------------------------------------------------------------- today's change for ticker chips
class Quotes:
    """Change since the previous close, refreshed in the background for the tickers on screen."""

    def __init__(self, get: Callable, active: Callable[[], bool]):
        self.get, self.active = get, active
        self.val: dict[str, tuple[float, float | None]] = {}   # key -> (fetched at, change)
        self.want: dict[str, float] = {}                       # key -> last asked for
        self.lock, self.wake, self.version = threading.Lock(), threading.Event(), 0

    def need(self, keys: set[str]) -> None:
        now, new = time.time(), False
        with self.lock:
            for k in keys:
                new |= k not in self.val and k not in self.want
                self.want[k] = now
        if new:
            self.wake.set()

    def values(self, keys: set[str]) -> dict:
        with self.lock:
            return {k: self.val[k][1] for k in keys if k in self.val}

    def run(self) -> None:
        while True:
            self.wake.wait(15)
            self.wake.clear()
            if not self.active():
                continue
            now = time.time()
            with self.lock:
                for k in [k for k, t in self.want.items() if now - t > 600]:
                    del self.want[k]
                us = [k for k in self.want if not k.endswith(CA_KEY) and k not in COINS and now - self.val.get(k, (0, None))[0] > 30]
                cr = [k for k in self.want if k in COINS and now - self.val.get(k, (0, None))[0] > 30]
                ca = [k for k in self.want if k.endswith(CA_KEY) and now - self.val.get(k, (0, None))[0] > 120]
            got = {}
            for i in range(0, len(us), 100):
                try:
                    js = self.get(f"{DATA}/v2/stocks/snapshots", {"symbols": ",".join(us[i:i + 100]), "feed": "iex"}) or {}
                    for s in us[i:i + 100]:
                        got[s] = _snap_change(js.get(s) or {})
                except Exception:
                    pass
            if ca:
                got.update(_yahoo_changes(ca))
            if cr:                                            # coins: 24-hour change (2026-12-03)
                try:
                    got.update(change_24h(self.get, cr))
                except Exception:
                    pass
            if got:
                with self.lock:
                    for k, v in got.items():
                        self.val[k] = (now, v)
                    self.version += 1


def _snap_change(x: dict) -> float | None:
    lt, db, pb = x.get("latestTrade") or {}, x.get("dailyBar") or {}, x.get("prevDailyBar") or {}
    try:
        p = float(lt["p"])
        same_day = str(lt.get("t", ""))[:10] == str(db.get("t", ""))[:10]
        ref = float(pb["c"]) if same_day else float(db["c"])   # before today's first trade: vs the last close
        return p / ref - 1
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None


def _yahoo_changes(keys: list[str]) -> dict:
    out = {k: None for k in keys}
    try:
        import yfinance as yf
        df = yf.download(keys, period="5d", interval="1d", progress=False, auto_adjust=False, group_by="ticker",
                         threads=True)
        for k in keys:
            try:
                c = (df[k] if isinstance(df.columns, pd.MultiIndex) else df)["Close"].dropna()
                if len(c) >= 2:
                    out[k] = float(c.iloc[-1] / c.iloc[-2] - 1)
            except Exception:
                pass
    except Exception:
        pass
    return out


# ----------------------------------------------------------------------------- the feed
class LiveNews:
    def __init__(self, store: Path, keys: dict, get: Callable, us_names: Callable[[], dict],
                 watch: Callable[[], list], movers: Callable[[], set], active: Callable[[], bool],
                 classify: Callable[[dict], dict]):
        self.keys, self.get, self.watch, self.movers, self.active, self.classify = keys, get, watch, movers, active, classify
        self.us_names = us_names
        self.u = Universe(store, us_names)
        self.q = Quotes(get, active)
        self.items: deque = deque(maxlen=KEEP)
        self.seen: dict[str, int] = {}
        self.heads: dict[str, int] = {}                        # one story, one row: the feed's articles also reach Yahoo
        self.seq = 0
        self.lock = threading.Lock()
        self.status = {"us": {"state": "starting"}, "ca": {"state": "starting"}}
        self.last_bz: datetime | None = None

    # -- storage
    def _add(self, it: dict) -> bool:
        hk = re.sub(r"[^a-z0-9]+", " ", (it.get("h") or "").lower()).strip()[:80]
        with self.lock:
            if it["key"] in self.seen or (hk and hk in self.heads):
                return False
            self.seq += 1
            it["id"] = self.seq
            self.items.append(it)
            self.seen[it["key"]] = self.seq
            if hk:
                self.heads[hk] = self.seq
            if len(self.seen) > KEEP * 2:                      # forget keys that fell out of the buffer
                live = {x["key"] for x in self.items}
                self.seen = {k: v for k, v in self.seen.items() if k in live}
                oldest = self.items[0]["id"]
                self.heads = {k: v for k, v in self.heads.items() if v >= oldest}
            return True

    def add_items(self, items: list[dict]) -> int:
        """Stories from other sources (Yahoo for the watchlist), in morenews.py's format."""
        n = 0
        for x in sorted(items, key=lambda x: x.get("created_at") or ""):
            c = self.classify({"headline": x["headline"], "symbols": x.get("symbols") or []})
            n += self._add({"key": f"x:{x['id']}", "t": x["created_at"], "h": x["headline"], "u": x["url"],
                            "src": x.get("source") or x.get("via") or "Yahoo", "us": list(c.get("symbols") or []), "ca": [],
                            "tag": c.get("tag"), "tone": c.get("tone"), "sum": x.get("summary") or ""})
        return n

    def _add_bz(self, n: dict) -> None:
        t = n.get("created_at") or n.get("updated_at") or _iso(datetime.now(timezone.utc))
        c = self.classify(n)
        self._add({"key": f"bz:{n.get('id')}", "t": t, "h": html.unescape(n.get("headline") or "").strip(),
                   "u": n.get("url"), "src": publisher(n.get("url")), "us": list(c.get("symbols") or []), "ca": [],
                   "tag": c.get("tag"), "tone": c.get("tone"), "sum": (n.get("summary") or "")[:300]})
        try:
            tt = datetime.fromisoformat(t.replace("Z", "+00:00"))
            if self.last_bz is None or tt > self.last_bz:
                self.last_bz = tt
        except ValueError:
            pass

    # -- US: Alpaca's stream, with the archive for gaps
    def backfill(self, since: datetime | None = None, pages: int = 3) -> None:
        token = None
        for _ in range(pages):
            p = {"limit": 50, "sort": "desc"}
            if since:
                p["start"] = _iso(since)
            if token:
                p["page_token"] = token
            js = self.get(f"{DATA}/v1beta1/news", p) or {}
            for n in reversed(js.get("news", [])):
                self._add_bz(n)
            token = js.get("next_page_token")
            if not token:
                break

    def backfill_top(self, hours: int = 8, pages: int = 4) -> None:
        """The top stocks' own recent headlines (on a busy day the newest 150 of all news cover only half an hour, mostly
        small companies). Added 2026-12-01."""
        syms = sorted(self.u.us_top | self.u.ca_us | set(self.watch()))
        if not syms:
            return
        since, token = datetime.now(timezone.utc) - timedelta(hours=hours), None
        for _ in range(pages):
            p = {"symbols": ",".join(syms), "start": _iso(since), "limit": 50, "sort": "desc"}
            if token:
                p["page_token"] = token
            js = self.get(f"{DATA}/v1beta1/news", p) or {}
            for n in reversed(js.get("news", [])):
                self._add_bz(n)
            token = js.get("next_page_token")
            if not token:
                break

    async def _stream(self) -> None:
        import websockets

        wait = 2
        while True:
            try:
                self.status["us"] = {"state": "connecting", "since": _iso(datetime.now(timezone.utc))}
                async with websockets.connect(WS_URL, ping_interval=20, ping_timeout=20, open_timeout=20,
                                              max_size=None) as ws:
                    await ws.recv()                                        # [{"T":"success","msg":"connected"}]
                    await ws.send(json.dumps({"action": "auth", "key": self.keys["APCA-API-KEY-ID"],
                                              "secret": self.keys["APCA-API-SECRET-KEY"]}))
                    reply = json.loads(await ws.recv())
                    if not any(m.get("msg") == "authenticated" for m in reply):
                        raise RuntimeError(f"not authenticated: {reply}")
                    await ws.send(json.dumps({"action": "subscribe", "news": ["*"]}))
                    if self.last_bz:                                       # fill the gap since the last headline
                        try:
                            await asyncio.to_thread(self.backfill, self.last_bz - timedelta(minutes=2), 6)
                        except Exception:
                            pass
                    self.status["us"] = {"state": "live", "since": _iso(datetime.now(timezone.utc))}
                    wait = 2
                    async for raw in ws:
                        for m in json.loads(raw):
                            if m.get("T") == "n":
                                self._add_bz(m)
                                self.status["us"]["last"] = _iso(datetime.now(timezone.utc))
                            elif m.get("T") == "error":
                                raise RuntimeError(f"{m.get('code')} {m.get('msg')}")
            except Exception as exc:
                msg = str(exc)
                self.status["us"] = {"state": "retrying", "note": msg[:160], "since": _iso(datetime.now(timezone.utc))}
                await asyncio.sleep(60 if "limit" in msg or "406" in msg else wait)
                wait = min(60, wait * 2)

    # -- Canada: Cision's newswire
    def poll_cision(self) -> int:
        r = requests.get(CISION, headers=RSS_UA, timeout=20)
        r.raise_for_status()
        added = 0
        for it in reversed(ET.fromstring(r.content).findall(".//item")):
            link = (it.findtext("link") or "").strip()
            guid = (it.findtext("guid") or link).strip()
            title = html.unescape(it.findtext("title") or "").strip()
            desc = html.unescape(re.sub(r"<[^>]+>", " ", it.findtext("description") or ""))
            desc = re.sub(r"\s+", " ", desc).strip()
            try:
                t = _iso(parsedate_to_datetime(it.findtext("pubDate")))
            except Exception:
                t = _iso(datetime.now(timezone.utc))
            us, ca = [], []
            for ex, sym in TICK.findall(title + " " + desc):
                if ex in CA_EX:
                    if (CA_EX[ex], sym) not in ca:
                        ca.append((CA_EX[ex], sym))
                elif sym not in us:
                    us.append(sym)
            c = self.classify({"headline": title, "symbols": us})
            added += self._add({"key": f"cn:{guid}", "t": t, "h": title, "u": link, "src": "Cision", "us": us,
                                "ca": ca, "tag": c.get("tag"), "tone": c.get("tone"), "sum": desc[:300]})
        return added

    def _cision_loop(self) -> None:
        first = True
        while True:
            if first or self.active():
                try:
                    n = self.poll_cision()
                    self.status["ca"] = {"state": "ok", "checked": _iso(datetime.now(timezone.utc)), "added": n}
                except Exception as exc:
                    self.status["ca"] = {"state": "error", "checked": _iso(datetime.now(timezone.utc)),
                                         "note": f"{type(exc).__name__}: {str(exc)[:120]}"}
                first = False
            now = datetime.now(NY)
            time.sleep(30 if now.weekday() < 5 and 7 <= now.hour < 19 else 120)

    def start(self) -> None:
        def boot():
            try:
                self.u.load()
            except Exception as exc:
                self.u.note = f"member lists failed ({type(exc).__name__})"
            try:
                self.backfill()
                self.backfill_top()
            except Exception as exc:
                self.status["us"] = {"state": "retrying", "note": f"archive: {exc}"[:160]}
            threading.Thread(target=lambda: asyncio.run(self._stream()), daemon=True).start()
        threading.Thread(target=boot, daemon=True).start()
        threading.Thread(target=self._cision_loop, daemon=True).start()
        threading.Thread(target=self.q.run, daemon=True).start()

    # -- what the page asks for
    def _chips(self, it: dict, watch: set, movers: set, names: dict) -> list[dict]:
        u, out, used = self.u, [], set()
        for ex, s in it["ca"]:
            us = u.us_of.get(s) if ex == "TSX" else None
            if us is None and s in it["us"] and s in names:    # "(TSX: XYZ) (NYSE: XYZ)": the same company
                us = s
            if us:
                used.add(us)
                out.append({"s": us, "lab": "CA", "q": us, "href": f"/stock/{us}", "m": "CA", "w": us in watch,
                            "top": (ex == "TSX" and s in u.tsx) or us in u.us_top or us in watch or us in movers})
            else:
                out.append({"s": s, "lab": ex, "q": yahoo_symbol(ex, s), "m": "CA", "w": False,
                            "href": f"https://money.tmx.com/en/quote/{s}" if ex in ("TSX", "TSXV") else None,
                            "top": ex == "TSX" and s in u.tsx})
        for s in it["us"]:
            if s in used:
                continue
            if s not in names and s in u.tsx:                  # a TSX 60 symbol in a feed tag (dotted tags like
                                                               # ADDT.B can be Swedish, so only known Toronto members)
                us = u.us_of.get(s)
                if us and us not in used:
                    used.add(us)
                    out.append({"s": us, "lab": "CA", "q": us, "href": f"/stock/{us}", "m": "CA", "w": us in watch,
                                "top": True})
                elif not us:
                    out.append({"s": s, "lab": "TSX", "q": yahoo_symbol("TSX", s), "m": "CA", "w": False,
                                "href": f"https://money.tmx.com/en/quote/{s}", "top": True})
                continue
            if s in COINS:                                    # a coin (2026-12-03): its 24-hour move and its page
                out.append({"s": s, "lab": "", "q": s, "m": "CRYPTO", "w": s in watch, "href": f"/crypto/{COINS[s]['short']}",
                            "top": s in watch})
                continue
            if names and s not in names and not s.startswith("^"):
                continue                                      # not a US listing (private .PVT, foreign, other coins): no chip
            ca = s in u.ca_us
            out.append({"s": s, "lab": "CA" if ca else "", "q": s if s in names else "", "m": "CA" if ca else "US",
                        "w": s in watch, "href": f"/stock/{s}" if s in names else None,
                        "top": ca or s in u.us_top or s in watch or s in movers})
        out.sort(key=lambda c: (not c["w"], not c["top"]))
        return out

    def view(self, scope: str, after: int, limit: int = 150) -> dict:
        watch, movers, names = set(self.watch()), set(self.movers()), self.us_names() or {}
        with self.lock:
            items = list(self.items)
            last = self.seq
        out, keys = [], set()
        for it in sorted(items, key=lambda x: x["t"], reverse=True):
            ch = self._chips(it, watch, movers, names)
            top, w = any(c["top"] for c in ch), any(c["w"] for c in ch)
            ok = {"top": top, "watch": w, "all": True,
                  "us": any(c["m"] == "US" and c["top"] for c in ch),
                  "ca": any(c["m"] == "CA" for c in ch), "crypto": any(c["m"] == "CRYPTO" for c in ch)}.get(scope, top)
            if not ok:
                continue
            ch = ch[:5]
            keys |= {c["q"] for c in ch if c["q"]}
            if it["id"] > after:
                out.append({"id": it["id"], "t": it["t"], "h": it["h"], "u": it["u"], "src": it["src"],
                            "tag": it["tag"], "tone": it["tone"], "sum": it["sum"], "chips": ch, "top": top, "watch": w})
            if len(keys) > 400 or len(out) >= limit:
                break
        self.q.need(keys)
        today = datetime.now(NY).date().isoformat()
        n_today = sum(1 for it in items if datetime.fromisoformat(it["t"].replace("Z", "+00:00")).astimezone(NY)
                      .date().isoformat() == today)
        return {"scope": scope, "items": out, "last": last, "cv": self.q.version, "keys": sorted(keys),
                "status": {**self.status, "universe": {"us": len(self.u.us_top), "tsx": len(self.u.tsx),
                                                       "interlisted": len(self.u.us_of), "note": self.u.note},
                           "today": n_today, "held": len(items)}}
