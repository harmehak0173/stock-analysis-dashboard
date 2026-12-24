"""Stock Analysis Dashboard: a small web app that runs on your own computer only (http://127.0.0.1:8765).
Built 2026-11-23: a professional dashboard of the latest market-moving news
with the move options are priced for, stocks leaning up and leaning down, a watchlist editable from
the page, a clickable history page per stock, and a 1-day / 7-day / 30-day / 90-day / 1-year window.

Start it with scripts/news_dashboard.py --open (a desktop shortcut can run it), or:
    .venv\\Scripts\\python.exe -m uvicorn dashboard.server:app --host 127.0.0.1 --port 8765
It stops by itself after 6 hours without use.

Data: Alpaca (full-market prices ~16 minutes delayed on the free plan, plus real-time IEX trades for the live
prices; options; news; company list) using the keys in .env; Yahoo (earnings dates, company descriptions,
analyst data, more headlines); Nasdaq.com (headlines, big holders). Nothing leaves this laptop except those data
requests; the server only listens on 127.0.0.1.

Definitions used on the page:
  - Window: 1D, 7D, 30D, 90D, 1Y = 1, 5, 21, 63, 252 trading sessions. Moves are measured from the
    close that many sessions ago; headlines are counted from that same close.
  - Expected move over the window = 0.8 x implied volatility x sqrt(sessions / 252): the price of an
    at-the-money call plus put, as a % of the stock price. Implied volatility comes from the options
    expiring about a month out (earnings rows use the expiry just after the report, so they include
    the report). The stock ends inside +/- this range a bit more than half the time.
  - Lean score (-4 to +4): tone of the window's headlines (+/-2 at most) plus analyst upgrades/
    downgrades and price-target changes (+/-2 at most). The three trend signals it also had (price vs
    50-day average, 50-day vs 200-day, 3-month return) were removed on 2026-11-24:
    over 2017-2026 they did not predict returns (scripts/lean_backtest.py, scripts/odds_research.py).
    The headline part didn't either in its shorter test (May-Dec 2026).
"""

from __future__ import annotations

import io
import json
import math
import os
import re
import sys
import threading
import time
import traceback
import contextvars
from collections import deque
import functools
import hashlib
import heapq
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from starlette.concurrency import run_in_threadpool
from urllib.parse import quote as urlquote, unquote
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent.parent
STATIC = Path(__file__).resolve().parent / "static"
STORE = ROOT / "data" / "news"
WATCH_FILE = STORE / "watchlist.json"
sys.path.insert(0, str(ROOT / "scripts"))
from alpaca_data import _keys  # noqa: E402

from .signals import CEO_CFO, FUND, OFFICER, POPULAR, lean, tone_of  # noqa: E402
from .signals import classify as _classify  # noqa: E402
from .relevance import Names  # noqa: E402
from .headlines import tones  # noqa: E402
from .calls import firms_now, in_todays_shares, merge as merge_calls, read_calls  # noqa: E402
from .company import company_forecasts, make_profile, target_record, yahoo_analysts  # noqa: E402
from .live import LiveNews, yahoo_symbol  # noqa: E402
from .morenews import merge as merge_news, nasdaq_news, publisher, yahoo_news  # noqa: E402
from .prices import LivePrices  # noqa: E402
from . import crypto  # noqa: E402
from .crypto import BY_SHORT, COINS  # noqa: E402

NY = ZoneInfo("America/New_York")
DATA = "https://data.alpaca.markets"
TRADE = "https://paper-api.alpaca.markets/v2"
SESSIONS = {1: 1, 7: 5, 30: 21, 90: 63, 365: 252}
DEFAULT_WATCH = ["NVDA", "TSLA", "MU", "MUU", "QQQ", "SPY"]
INDEXES = ["SPY", "QQQ", "IWM", "DIA"]


# ----------------------------------------------------------------------------- plumbing
# Background work (keep_warm, the news and price streams, rebuilds after a page was served) runs with BG set, so its
# Alpaca requests wait for free capacity instead of queueing ahead of a page (2026-12-01: a stock page took 17 s while
# the start-up warm-up filled the queue, and 1 s once it was done).
BG = contextvars.ContextVar("bg", default=False)
PRIO = contextvars.ContextVar("prio", default=1.0)          # lower = sooner; background work is always 2


def priority(level: float):
    """Give an endpoint's Alpaca requests a place in the queue: 0 = a page's main numbers and chart, 1 = the cards near
    the top of a page, 1.2 / 1.4 = cards further down (they load in the order you see them)."""
    def deco(fn):
        @functools.wraps(fn)
        def wrap(*a, **k):
            tok = PRIO.set(level)
            try:
                return fn(*a, **k)
            finally:
                PRIO.reset(tok)
        return wrap
    return deco


crit = priority(0)


def in_bg(fn, *a, **k):
    BG.set(True)
    return fn(*a, **k)


class CtxPool:
    """Two thread pools behind one name: background work (BG set) gets its own workers, so a page's tasks never wait
    behind it for a free thread. Tasks inherit the caller's BG flag."""

    def __init__(self, max_workers: int, bg_workers: int = 6):
        self.fg, self.bg = ThreadPoolExecutor(max_workers=max_workers), ThreadPoolExecutor(max_workers=bg_workers)

    def submit(self, fn, /, *args, **kwargs):
        ex = self.bg if BG.get() else self.fg
        return ex.submit(contextvars.copy_context().run, fn, *args, **kwargs)

    def map(self, fn, *iterables, timeout=None):
        futures = [self.submit(fn, *args) for args in zip(*iterables)]
        return (f.result(timeout) for f in futures)


class Client:
    """Alpaca requests shared by all threads, kept under the free plan's 200 requests a minute. Requests take turns by
    priority, then arrival: 0 = a page's main numbers and chart, 1 = its other cards, 2 = background work (which also
    stays under 120 a minute). A cold stock page needs ~35 requests (~12 s at 3 a second), so the order matters."""

    def __init__(self, per_minute: int = 180, bg_per_minute: int = 120):
        self.s = requests.Session()
        self.s.headers.update(_keys())
        self.cv = threading.Condition()
        self.gap, self.bg_gap = 60.0 / per_minute, 60.0 / bg_per_minute
        self.next_slot = self.next_bg = 0.0
        self.heap, self.seq = [], 0
        self.log = deque(maxlen=600)                       # (asked at, priority, waited s, took s, path, thread) for /api/debug/alpaca

    def _turn(self, prio: int) -> None:
        with self.cv:
            self.seq += 1
            me = (prio, self.seq)
            heapq.heappush(self.heap, me)
            while True:
                now = time.time()
                if self.heap[0] == me:
                    ready = max(self.next_slot, self.next_bg if prio >= 2 else 0.0)
                    if now >= ready:
                        heapq.heappop(self.heap)
                        self.next_slot = now + self.gap
                        if prio >= 2:
                            self.next_bg = now + self.bg_gap
                        self.cv.notify_all()
                        return
                    self.cv.wait(timeout=ready - now)
                else:
                    self.cv.wait(timeout=0.5)

    def get(self, url: str, params: dict | None = None, bg: bool | None = None):
        prio = 2 if (BG.get() if bg is None else bg) else PRIO.get()
        for attempt in range(6):
            asked = time.time()
            self._turn(prio)
            granted = time.time()
            self.log.append([round(asked, 2), prio, round(granted - asked, 2), None, url.split("alpaca.markets")[-1][:60],
                             threading.current_thread().name[:24]])
            try:
                r = self.s.get(url, params=params, timeout=40)
                self.log[-1][3] = round(time.time() - granted, 2) if self.log else None
            except requests.RequestException:
                time.sleep(1 + attempt)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(min(30, 2 ** attempt))
                continue
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        raise RuntimeError(f"Alpaca kept failing: {url}")


class TTL:
    """Time-limited cache; callers asking for the same key at the same time share one fetch."""

    def __init__(self):
        self.d, self.lock, self.keylocks, self.bg_building = {}, threading.Lock(), {}, set()

    def get(self, key, ttl: float, fn):
        with self.lock:
            hit = self.d.get(key)
            kl = self.keylocks.setdefault(key, threading.Lock())
            bg_busy = key in self.bg_building
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        if bg_busy and not BG.get():                         # don't queue a page behind slow background work
            val = fn()
            with self.lock:
                self.d[key] = (time.time(), val)
            return val
        with kl:
            with self.lock:
                hit = self.d.get(key)
            if hit and time.time() - hit[0] < ttl:
                return hit[1]
            mine = BG.get()
            if mine:
                with self.lock:
                    self.bg_building.add(key)
            try:
                val = fn()
            finally:
                if mine:
                    with self.lock:
                        self.bg_building.discard(key)
            with self.lock:
                self.d[key] = (time.time(), val)
            return val


api = Client()
cache = TTL()
pool = CtxPool(max_workers=6)
io_pool = CtxPool(max_workers=10)                         # parallel Alpaca pages
LAST_DAYS = [7]                                           # the window the main page asked for last
DISK = STORE / "cache"                                    # copies that make a restart instant


def _disk_load(name: str):
    try:
        js = json.loads((DISK / name).read_text(encoding="utf-8"))
        return js["saved"], js["data"]
    except Exception:
        return None


def _disk_save(name: str, val) -> None:
    try:
        DISK.mkdir(parents=True, exist_ok=True)
        tmp = DISK / (name + ".tmp")
        tmp.write_text(json.dumps({"saved": time.time(), "data": val}), encoding="utf-8")
        tmp.replace(DISK / name)
    except Exception:
        pass


_swr = {"lock": threading.Lock(), "busy": set()}


def swr(key: tuple, fresh: float, build, disk_name: str):
    """Answer at once with the newest copy we have (memory, else the one saved on disk, so even a restart is instant)
    and rebuild it in the background once it is older than `fresh` seconds. Returns (value, age in seconds)."""
    hit = cache.d.get(key)
    if hit is None and (hit := _disk_load(disk_name)) is not None:
        with cache.lock:
            hit = cache.d.setdefault(key, hit)
    if hit is None:
        val = cache.get(key, 0, build)
        _disk_save(disk_name, val)
        return val, 0.0
    age = time.time() - hit[0]
    if age > fresh:
        with _swr["lock"]:
            go = key not in _swr["busy"]
            _swr["busy"].add(key)
        if go:
            def run():
                BG.set(True)
                try:
                    _disk_save(disk_name, cache.get(key, fresh, build))
                except Exception:                            # the page keeps its last copy; the reason goes to the log
                    print(f"{datetime.now(NY):%H:%M:%S} couldn't refresh {key}", flush=True)
                    traceback.print_exc()
                finally:
                    with _swr["lock"]:
                        _swr["busy"].discard(key)
            threading.Thread(target=run, daemon=True).start()
    return hit[1], age


def refresh(key: tuple, max_age: float, build, disk_name: str):
    """keep_warm's version: rebuild now (in this thread) if older than max_age."""
    hit = cache.d.get(key)
    if hit is None and (hit := _disk_load(disk_name)) is not None:
        with cache.lock:
            hit = cache.d.setdefault(key, hit)
    if hit is None or time.time() - hit[0] > max_age:
        val = cache.get(key, 0, build)
        _disk_save(disk_name, val)
        return val
    return hit[1]
LAST_USE = [time.time()]


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def num(x):
    return None if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))) else float(x)


# ----------------------------------------------------------------------------- reference data
def assets() -> dict:
    """Every active US-listed stock and fund (symbol -> name), saved to disk once a day."""
    f = STORE / "assets.json"

    def load():
        today = datetime.now(NY).date().isoformat()
        try:
            js = json.loads(f.read_text(encoding="utf-8"))
            if js.get("date") == today and len(js.get("assets", {})) > 1000:
                return js["assets"]
        except Exception:
            pass
        rows = api.get(f"{TRADE}/assets", {"status": "active", "asset_class": "us_equity"}) or []
        out = {a["symbol"]: {"name": a.get("name") or ""} for a in rows}
        STORE.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"date": today, "assets": out}), encoding="utf-8")
        return out
    return cache.get("assets", 12 * 3600, load)


def name_of(sym: str) -> str:
    return assets().get(sym, {}).get("name", "")


def is_fund(sym: str) -> bool:
    return sym in INDEXES or bool(FUND.search(name_of(sym)))


# Which stocks a headline is about (2026-12-06; dashboard/relevance.py): a tagged stock keeps a story only if the
# headline names it. Every list of headlines goes through classify() below: the main page, live news, stock pages, the
# lean score and the coins' headlines. Coins and index tags are kept as tagged; funds on stories about funds or the market.
def names_index() -> Names:
    a = assets()
    return cache.get(("names_idx", len(a)), 12 * 3600, lambda: Names({s: v.get("name") or "" for s, v in a.items()}))


FUND_NEWS = re.compile(r"(?i)\b(ETFs?|index|indexes|S&P|Nasdaq|Dow|Russell|small[- ]caps?|leveraged|inverse)\b")


def classify(n: dict) -> dict:
    """signals.classify, keeping only the stocks the headline names. A fund keeps a story about ETFs, indexes or the
    market ("3 Leveraged ETFs ...", "Nasdaq ..."), not one Yahoo merely tagged it on ("Biotech Stocks Open December
    Strong", "... Into a Sports-Team Fund")."""
    c = _classify(n)
    h = c.get("headline") or ""
    market = bool(FUND_NEWS.search(h))
    c["symbols"] = names_index().keep(h, c.get("symbols") or [],
                                      lambda s: s in COINS or s.startswith("^") or (market and is_fund(s)))
    own = [s for s in c["symbols"] if not s.startswith("^")]
    c["tones"] = tones(h, own, names_index().names_it)             # each company's own reading, when they differ
    if c["tones"] and (len(own) == 1 or not any(c["tones"].values())):
        c["tone"] = c["tones"][own[0]]
        c["analyst"] = c["tone"] if c["analyst"] else 0
    return c


def calendar() -> list[tuple[date, datetime]]:
    def load():
        start = (datetime.now(NY).date() - timedelta(days=500)).isoformat()
        end = (datetime.now(NY).date() + timedelta(days=200)).isoformat()
        cal = api.get(f"{TRADE}/calendar", {"start": start, "end": end}) or []
        return [(date.fromisoformat(c["date"]), datetime.combine(date.fromisoformat(c["date"]),
                 datetime.strptime(c["close"], "%H:%M").time(), NY)) for c in cal]
    return cache.get("calendar", 12 * 3600, load)


def clock() -> dict:
    return cache.get("clock", 60, lambda: api.get(f"{TRADE}/clock") or {})


def sessions_until(d: date) -> int:
    today = datetime.now(NY).date()
    return max(1, sum(1 for s, _ in calendar() if today < s <= d))


def load_watch_stocks() -> list[str]:
    """The watchlist without its coins (2026-12-03): what the stock-only work (lists, earnings, options, company
    summaries) reads."""
    return [s for s in load_watch() if s not in COINS]


def load_watch() -> list[str]:
    try:
        return json.loads(WATCH_FILE.read_text(encoding="utf-8"))
    except Exception:
        return list(DEFAULT_WATCH)


def save_watch(w: list[str]) -> None:
    STORE.mkdir(parents=True, exist_ok=True)
    WATCH_FILE.write_text(json.dumps(w), encoding="utf-8")


# ----------------------------------------------------------------------------- prices
_bars: dict[str, tuple[float, pd.DataFrame, float]] = {}   # symbol -> (refreshed, bars, full download time)
_bars_lock = threading.Lock()
_bars_fetch = threading.Lock()
COLS = ["o", "h", "l", "c", "v"]


def daily_bars(symbols: list[str], ttl: float = 600) -> dict[str, pd.DataFrame]:
    """About 420 days of daily bars per symbol at the prices really traded (adjusted for splits, not for dividends: taking
    dividends out of the past put the 52-week high of KO at $100.00 when it was $100.56; 2026-12-22). SIP, ~16 min delay."""
    if BG.get():
        with _bars_fetch:                                    # background: one big fetch at a time
            _fetch_bars(symbols, ttl)
    else:                                                    # a page: fetch what it needs now, never wait for that lock
        _fetch_bars(symbols, ttl)
    with _bars_lock:
        return {s: _bars[s][1] for s in symbols if s in _bars}


def _bar_pages(chunk: list[str], start: str, end: str) -> dict[str, list]:
    got: dict[str, list] = {s: [] for s in chunk}
    token = None
    while True:
        p = {"symbols": ",".join(chunk), "timeframe": "1Day", "start": start, "end": end, "limit": 10000,
             "adjustment": "split", "feed": "sip"}
        if token:
            p["page_token"] = token
        js = api.get(f"{DATA}/v2/stocks/bars", p) or {}
        for s, rows in (js.get("bars") or {}).items():
            got.setdefault(s, []).extend(rows)
        token = js.get("next_page_token")
        if not token:
            return got


def _frame(rows: list) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=COLS)
    df = pd.DataFrame(rows)
    df["d"] = pd.to_datetime(df["t"]).dt.tz_convert(NY).dt.date
    df = df[df["d"] <= datetime.now(NY).date()]          # never a next-day bar started by an overnight session
    return df.set_index("d")[COLS].astype(float)


BARS_FILE = DISK / "daily_bars_split.pkl"
_bars_saved = [0.0]


def _load_bars() -> None:
    """At start-up: the daily bars saved last time, so only the last two weeks need downloading."""
    try:
        saved = pd.read_pickle(BARS_FILE)
        with _bars_lock:
            for s, (_, df, t_full) in saved.items():
                _bars.setdefault(s, (0.0, df, t_full))
    except Exception:
        pass


def _save_bars(force: bool = False) -> None:
    if not force and time.time() - _bars_saved[0] < 300:
        return
    with _bars_lock:
        snap = dict(_bars)
    try:
        DISK.mkdir(parents=True, exist_ok=True)
        tmp = BARS_FILE.with_suffix(".tmp")
        pd.to_pickle(snap, tmp)
        tmp.replace(BARS_FILE)
        _bars_saved[0] = time.time()
    except Exception:
        pass


def _fetch_bars(symbols: list[str], ttl: float) -> None:
    now, today = time.time(), datetime.now(NY).date()
    with _bars_lock:
        stale = [s for s in symbols if s not in _bars or now - _bars[s][0] > ttl]
        # top up (last two weeks) if the full history is under a week old and ends within the last 10 days
        recent = {s for s in stale if s in _bars and len(_bars[s][1]) and now - _bars[s][2] < 7 * 86400
                  and (today - _bars[s][1].index[-1]).days <= 10}
    if not stale:
        return
    end = iso(datetime.now(timezone.utc) - timedelta(minutes=16))
    long_start = (today - timedelta(days=420)).isoformat() + "T00:00:00Z"

    def run(full, inc):
        jobs = []
        if full:                                             # ~30 symbols x 290 days fits one 10,000-bar page
            jobs += [(c, long_start) for c in (full[i:i + 30] for i in range(0, len(full), 30))]
        if inc:
            start = (today - timedelta(days=14)).isoformat() + "T00:00:00Z"
            jobs += [(c, start) for c in (inc[i:i + 200] for i in range(0, len(inc), 200))]
        return list(io_pool.map(lambda j: _bar_pages(j[0], j[1], end), jobs))

    redo = []
    results = run([s for s in stale if s not in recent], [s for s in stale if s in recent])
    with _bars_lock:
        for got in results:
            for s, rows in got.items():
                new = _frame(rows)
                if s in recent:
                    old = _bars[s][1]
                    both = [d for d in old.index.intersection(new.index) if d < new.index[-1]] if len(new) else []
                    # a split or dividend since the full download re-scales the history: then download it all again
                    if both and (abs(old.loc[both, "c"] / new.loc[both, "c"] - 1) > 0.002).any():
                        redo.append(s)
                        continue
                    merged = pd.concat([old[~old.index.isin(new.index)], new]).sort_index() if len(new) else old
                    _bars[s] = (now, merged, _bars[s][2])
                else:
                    _bars[s] = (now, new, now)
    if redo:
        with _bars_lock:
            for got in run(redo, []):
                for s, rows in got.items():
                    _bars[s] = (now, _frame(rows), now)
    _save_bars()


def day_extremes(sym: str) -> dict:
    """The highest and lowest price of the last few sessions, from their 5-minute bars, which leave out false prints."""
    def load():
        now = datetime.now(timezone.utc) - timedelta(minutes=16)
        js = api.get(f"{DATA}/v2/stocks/bars", {"symbols": sym, "timeframe": "5Min", "start": iso(now - timedelta(days=5)), "end": iso(now),
                                                "limit": 10000, "adjustment": "split", "feed": "sip"}) or {}
        out = {}
        for r in (js.get("bars") or {}).get(sym, []):
            t = pd.Timestamp(r["t"]).tz_convert(NY)
            if 570 <= t.hour * 60 + t.minute < 960:
                h, l = out.get(t.date(), (r["h"], r["l"]))
                out[t.date()] = (max(h, r["h"]), min(l, r["l"]))
        return out
    try:
        return cache.get(("extremes", sym), 120, load)
    except Exception:
        return {}


def no_false_prints(sym: str, df: pd.DataFrame) -> pd.DataFrame:
    """Daily bars with a high or low that no 5-minute bar shows brought back to what really traded. Micron's low read
    $700.00 for a day on 2026-12-21, when it never traded under $781.66."""
    fix = {}
    for d, (h, l) in day_extremes(sym).items():
        if d in df.index:
            o, c = df.at[d, "o"], df.at[d, "c"]
            if df.at[d, "h"] > h * 1.01:
                fix[(d, "h")] = max(h, o, c)
            if df.at[d, "l"] < l * 0.99:
                fix[(d, "l")] = min(l, o, c)
    if not fix:
        return df
    df = df.copy()
    for (d, k), v in fix.items():
        df.at[d, k] = v
    return df


def window(days: int) -> dict:
    """The reference session for a window: moves are measured from its close, news counted from it."""
    k = SESSIONS.get(days, 5)
    spy = daily_bars(["SPY"]).get("SPY")
    last = spy.index[-1] if spy is not None and len(spy) else datetime.now(NY).date()
    cal = [c for c in calendar() if c[0] <= last]
    ref_date, ref_close = cal[-1 - k] if len(cal) > k else cal[0]
    # Once the next trading day is under way (from 8 pm, and until its first bars are in) a live price belongs to that day, so
    # its change counts from one session later: "1 day" is then the change since the last close (2026-12-22; it took two days)
    return {"days": days, "k": k, "last": last, "ref": ref_date, "refn": cal[-k][0] if len(cal) >= k else cal[0][0], "since": ref_close}


def metrics(sym: str, df: pd.DataFrame, w: dict) -> dict | None:
    if df is None or len(df) < 2 or df.index[-1] != w["last"]:
        return None
    c = df["c"]
    ref = c[c.index <= w["ref"]]
    if ref.empty:
        return None
    price, yr = float(c.iloc[-1]), last_52_weeks(df)
    out = {"sym": sym, "name": name_of(sym), "price": price, "chg": price / float(ref.iloc[-1]) - 1,
           "refn": float(c[c.index <= w["refn"]].iloc[-1]),
           "chg1d": price / float(c.iloc[-2]) - 1, "dv20": float((c * df["v"]).tail(20).mean()),
           "sma50": num(c.tail(50).mean()) if len(c) >= 50 else None,
           "sma200": num(c.tail(200).mean()) if len(c) >= 200 else None,
           "mom63": price / float(c.iloc[-64]) - 1 if len(c) >= 64 else None,
           "hi52": float(yr["h"].max()), "lo52": float(yr["l"].min())}
    return out


def last_52_weeks(df: pd.DataFrame) -> pd.DataFrame:
    return df[df.index >= df.index[-1] - timedelta(days=364)]


# ----------------------------------------------------------------------------- options: implied volatility
def bs_price(cp: str, S: float, K: float, T: float, v: float, r: float = 0.04) -> float:
    N = lambda x: 0.5 * (1 + math.erf(x / math.sqrt(2)))
    d1 = (math.log(S / K) + (r + v * v / 2) * T) / (v * math.sqrt(T))
    d2 = d1 - v * math.sqrt(T)
    return S * N(d1) - K * math.exp(-r * T) * N(d2) if cp == "C" else K * math.exp(-r * T) * N(-d2) - S * N(-d1)


def solve_iv(cp: str, price: float, S: float, K: float, T: float) -> float | None:
    lo, hi = 0.01, 5.0
    if price <= max(0.0, (S - K) if cp == "C" else (K - S)) or T <= 0:
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if bs_price(cp, S, K, T, mid) < price else (lo, mid)
    return (lo + hi) / 2


def iv_at(sym: str, expiry: date, spot: float) -> float | None:
    """At-the-money implied volatility for one expiry (average of the nearest call and put)."""
    def load():
        js = api.get(f"{DATA}/v1beta1/options/snapshots/{sym}", {"expiration_date": expiry.isoformat(),
                     "strike_price_gte": round(spot * 0.92, 2), "strike_price_lte": round(spot * 1.08, 2), "limit": 250})
        snaps = (js or {}).get("snapshots") or {}
        best = {}
        T = max(1, (expiry - datetime.now(NY).date()).days) / 365
        for s, sn in snaps.items():
            k, cp = int(s[-8:]) / 1000, s[-9]
            q = sn.get("latestQuote") or {}
            iv = sn.get("impliedVolatility")
            if not iv and q.get("bp") and q.get("ap"):
                iv = solve_iv(cp, (q["bp"] + q["ap"]) / 2, spot, k, T)
            if iv and 0.02 < iv < 6:
                d = abs(k - spot)
                if cp not in best or d < best[cp][0]:
                    best[cp] = (d, iv)
        vals = [v for _, v in best.values()]
        return sum(vals) / len(vals) if vals else None
    return cache.get(("iv", sym, expiry), 900, load)


def fridays_near(target: date) -> list[date]:
    sess = {d for d, _ in calendar()}
    out = []
    for delta in range(0, 22):
        for d in (target + timedelta(days=delta), target - timedelta(days=delta)):
            if d.weekday() == 4 and d > datetime.now(NY).date():
                f = d
                while f not in sess and f > datetime.now(NY).date():
                    f -= timedelta(days=1)
                if f not in out:
                    out.append(f)
        if len(out) >= 3:
            break
    return out


def month_iv(sym: str, spot: float) -> float | None:
    """Implied volatility from the options expiring about a month out."""
    def load():
        today = datetime.now(NY).date()
        for exp in fridays_near(today + timedelta(days=30)):
            v = iv_at(sym, exp, spot)
            if v:
                return v
        return None
    return cache.get(("miv", sym), 900, load)


def expected_move(iv: float | None, sessions: int) -> float | None:
    return 0.8 * iv * math.sqrt(sessions / 252) if iv else None


# ----------------------------------------------------------------------------- news
NEWS_SLICES = {1: (1, 250), 7: (5, 100), 30: (10, 80), 90: (15, 60), 365: (24, 45)}   # slices, items per slice


def news_start() -> datetime:
    """Oldest headline Alpaca keeps (its archive started 2026-04-29 when this was written)."""
    def load():
        js = api.get(f"{DATA}/v1beta1/news", {"start": "2015-01-01T00:00:00Z", "limit": 1, "sort": "asc"}) or {}
        t = ((js.get("news") or [{}])[0]).get("created_at")
        return datetime.fromisoformat(t.replace("Z", "+00:00")) if t else datetime(2015, 1, 1, tzinfo=timezone.utc)
    return cache.get("news_start", 24 * 3600, load)


def news_from(since: datetime) -> datetime:
    return max(since.astimezone(timezone.utc), news_start())


def fetch_news(symbols: list[str], since: datetime, days: int, scale: float = 1.0) -> list[dict]:
    """Headlines since `since`, newest first. The window is cut into equal time slices and each slice
    keeps its newest items, so a 30-day or 1-year window covers the whole period, not just the last days."""
    slices, per = NEWS_SLICES.get(days, (5, 100))
    per = max(10, int(per * scale))
    key = ("news", tuple(sorted(symbols)), since.isoformat(), slices, per)

    def load():
        t0, t1 = news_from(since), datetime.now(timezone.utc)
        n = max(1, round(slices * (t1 - t0) / (t1 - since.astimezone(timezone.utc))))  # same density if the archive is shorter
        step = (t1 - t0) / n
        bounds = [(i, t0 + step * i, t0 + step * (i + 1)) for i in range(n)]

        def one(bd):
            i, a, z = bd
            out, token = [], None
            while len(out) < per:
                p = {"symbols": ",".join(symbols), "start": iso(a), "end": iso(z), "limit": 50, "sort": "desc"}
                if token:
                    p["page_token"] = token
                js = api.get(f"{DATA}/v1beta1/news", p) or {}
                out += [dict(n, _slice=i) for n in js.get("news", [])]
                token = js.get("next_page_token")
                if not token:
                    break
            return out[:per]

        def slice_of(n):
            try:
                t = datetime.fromisoformat(n["created_at"].replace("Z", "+00:00"))
                return min(len(bounds) - 1, max(0, int((t - t0) / step)))
            except Exception:
                return 0
        if len(bounds) > 1:                                  # quiet names: one page holds the whole window
            js = api.get(f"{DATA}/v1beta1/news", {"symbols": ",".join(symbols), "start": iso(t0), "end": iso(t1),
                                                  "limit": 50, "sort": "desc"}) or {}
            if not js.get("next_page_token"):
                return [dict(n, _slice=slice_of(n)) for n in js.get("news", [])]
        seen, items = set(), []
        for part in io_pool.map(one, bounds):
            for n in part:
                if n.get("id") not in seen:
                    seen.add(n.get("id"))
                    items.append(n)
        return sorted(items, key=lambda n: n.get("created_at", ""), reverse=True)
    return cache.get(key, 300, load)


def spread(items: list[dict], limit: int) -> list[dict]:
    """Up to `limit` items taken evenly across the window's time slices (biggest stories first), newest first."""
    groups: dict[int, list] = {}
    for n in items:
        groups.setdefault(n["slice"], []).append(n)
    for g in groups.values():
        g.sort(key=lambda n: (n["big"], n["time"] or ""), reverse=True)
    out, i = [], 0
    while len(out) < limit and any(i < len(g) for g in groups.values()):
        for g in groups.values():
            if i < len(g) and len(out) < limit:
                out.append(g[i])
        i += 1
    return sorted(out, key=lambda n: n["time"] or "", reverse=True)




# ----------------------------------------------------------------------------- earnings
def next_earnings(sym: str, horizon: int = 120) -> str | None:
    """Next earnings date from Yahoo (one request; about half a second)."""
    today = datetime.now(NY).date()
    try:
        import yfinance as yf
        ds = [d for d in (yf.Ticker(sym).calendar or {}).get("Earnings Date", []) if today <= d <= today + timedelta(days=horizon)]
        return ds[0].isoformat() if ds else None
    except Exception:
        return None


def earnings_file() -> Path:
    return STORE / f"earnings_{datetime.now(NY).date()}.json"


def earnings_dates() -> dict:
    """Earnings dates in the next 45 days for the popular names and the watchlist (Yahoo, once a day)."""
    today = datetime.now(NY).date()
    f = earnings_file()

    def load():
        out = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        missing = sorted(s for s in (set(POPULAR) | set(load_watch_stocks())) - set(out) - set(out.get("_none", []))
                         if not is_fund(s))
        if missing or "_sure" not in out:
            none = list(out.get("_none", []))
            for s in missing:
                d = next_earnings(s, 45)
                if d:
                    out[s] = d
                else:
                    none.append(s)
            out["_none"] = none
            ask = [s for s in out if s[0] != "_" and (s in missing or "_sure" not in out)]
            out["_sure"] = sorted(set(out.get("_sure", [])) | {s for s in ask if date_confirmed(s)})
            STORE.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(out), encoding="utf-8")
        return out
    full = cache.get(("earn", today), 6 * 3600, load)
    return {k: v for k, v in full.items() if k[0] != "_"}


def date_confirmed(sym: str) -> bool:
    """Whether the company has announced the date; Yahoo marks the others as estimates."""
    try:
        import yfinance as yf
        return (yf.Ticker(yahoo_sym(sym)).info or {}).get("isEarningsDateEstimate") is False
    except Exception:
        return False


def earnings_estimated() -> set:
    """Stocks whose next report date is an estimate, not yet announced by the company."""
    full = (cache.d.get(("earn", datetime.now(NY).date())) or (0, None))[1]
    if full is None:
        try:
            full = json.loads(earnings_file().read_text(encoding="utf-8"))
        except Exception:
            full = {}
    return {s for s in full if s[0] != "_" and s not in full.get("_sure", [])}


_earn = {"busy": False, "lock": threading.Lock()}


def earnings_now() -> dict:
    """Earnings dates if they're ready; otherwise start fetching them in the background and return what's on disk."""
    today = datetime.now(NY).date()
    if ("earn", today) in cache.d:
        return earnings_dates()
    with _earn["lock"]:
        if not _earn["busy"]:
            _earn["busy"] = True

            def run():
                try:
                    earnings_dates()
                finally:
                    _earn["busy"] = False
            pool.submit(run)
    f = earnings_file()
    try:
        return {k: v for k, v in json.loads(f.read_text(encoding="utf-8")).items() if k[0] != "_"} if f.exists() else {}
    except Exception:
        return {}


# ----------------------------------------------------------------------------- app
app = FastAPI(title="Stock Analysis Dashboard", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


# Endpoints that take a symbol in their path. A symbol no US exchange lists (a Yahoo index like ^GSPC, a private
# company like OPAI.PVT) gets one clean 404 here instead of each endpoint failing on Alpaca's 400 (2026-12-01).
SYM_API = re.compile(r"^/api/(?:stock|term|news|bars|details|quote|insiders|odds|earnreact|holders|signal"
                     r"|profile|analysts)/([^/]+)$")


@app.middleware("http")
async def touch(request: Request, call_next):
    LAST_USE[0] = time.time()
    m = SYM_API.match(request.url.path)
    if m:
        s = unquote(m.group(1)).strip().upper()
        try:
            known = await run_in_threadpool(assets)
        except Exception:
            known = None
        if known and len(known) > 1000 and s not in known:
            return JSONResponse({"detail": f"Unknown symbol {s}"}, status_code=404)
    resp = await call_next(request)
    if not request.url.path.startswith("/api/"):
        # Pages, CSS and JS: always revalidate (cheap 304) so an update shows up without a hard refresh.
        resp.headers["Cache-Control"] = "no-cache"
    else:
        # Data: never kept by the browser. With the Back button it would show its saved copy, for example a watchlist from before a change.
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def idle_watch():
    while True:
        time.sleep(60)
        if time.time() - LAST_USE[0] > 6 * 3600:          # was 90 minutes; idle is now nearly free (2026-12-01)
            _save_bars(force=True)
            os._exit(0)


threading.Thread(target=idle_watch, daemon=True).start()


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


# Market indexes that news sources tag stories with (Yahoo: ^GSPC, ^IXIC ...). An index can't be bought and Alpaca has
# no index data, so an index page opens the fund that tracks it (2026-12-01); None = no close fund, shown as a label
# only. The same list, with names, is INDEX_INFO in static/common.js.
INDEX_ETF = {"^GSPC": "SPY", "^SPX": "SPY", "^IXIC": "QQQ", "^NDX": "QQQ", "^DJI": "DIA", "^RUT": "IWM",
             "^VIX": None, "^TNX": None, "^GSPTSE": None}


@app.get("/stock/{sym}")
def stock_page(sym: str, request: Request):
    s = sym.strip().upper()
    if INDEX_ETF.get(s):
        days = request.query_params.get("days", "7")
        return RedirectResponse(f"/stock/{INDEX_ETF[s]}?days={urlquote(days)}&from={urlquote(s)}", status_code=307)
    return FileResponse(STATIC / "stock.html")


@app.get("/api/health")
def health():
    return {"ok": True}


@app.get("/api/debug/alpaca")
def debug_alpaca(since: float = 0):
    """The Alpaca request log (local diagnostics): when each request was asked for, its priority and its wait."""
    return [x for x in list(api.log) if x[0] >= since]


@app.get("/api/overview")
@crit
def overview(days: int = 7, fresh: bool = False):
    """The main page's data. Whatever copy we have is returned at once (from memory, or from disk after a restart)
    and rebuilt in the background when over 90 seconds old; `age_s` tells the page how old it is, so it can ask again."""
    if days not in SESSIONS:
        days = 7
    LAST_DAYS[0] = days
    key = ("overview", days)
    if fresh:
        val = cache.get(key, 0, lambda: build_overview(days))
        _disk_save(f"overview_{days}.json", val)
        return dict(val, age_s=0)
    val, age = swr(key, 90, lambda: build_overview(days), f"overview_{days}.json")
    return dict(val, age_s=int(age))


def forget_overviews() -> None:
    """After a watchlist change: drop every copy, so the next page load shows the new list."""
    with cache.lock:
        for k in [k for k in cache.d if isinstance(k, tuple) and k[0] == "overview"]:
            del cache.d[k]
    for f in DISK.glob("overview_*.json"):
        try:
            f.unlink()
        except Exception:
            pass


_liquid = {"busy": False}


def liquid_stocks() -> list[str]:
    """Every US company that trades about $40M+ a day, for the top gainers and losers (2026-12-22: until then only some 200
    well-known and most active names were looked at, and most of the day's real movers were missing). Worked out in the
    background once per session from the last month's bars of all listed companies; the last list serves meanwhile."""
    f = STORE / "liquid.json"
    try:
        js = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        js = {"day": "", "syms": []}
    last = max((d for d, close in calendar() if close + timedelta(minutes=30) < datetime.now(NY)), default=None)
    if last and js["day"] < last.isoformat() and not _liquid["busy"]:
        _liquid["busy"] = True

        def work():
            BG.set(True)
            try:
                names = [s for s in assets() if s.isalpha() and len(s) <= 5 and not is_fund(s)]
                start, end, keep = (last - timedelta(days=30)).isoformat() + "T00:00:00Z", iso(datetime.now(timezone.utc) - timedelta(minutes=16)), []
                for i in range(0, len(names), 300):
                    for s, rows in _bar_pages(names[i:i + 300], start, end).items():
                        v = [r["c"] * r["v"] for r in rows[-20:]]
                        if v and rows[-1]["c"] >= 4 and sum(v) / len(v) >= 40e6:
                            keep.append(s)
                if len(keep) > 300:
                    f.write_text(json.dumps({"day": last.isoformat(), "syms": sorted(keep)}), encoding="utf-8")
                    daily_bars(sorted(keep))                 # their year of prices, so the next refresh has them at hand
                    _save_bars(force=True)
            finally:
                _liquid["busy"] = False
        threading.Thread(target=work, daemon=True).start()
    with _bars_lock:
        have = [s for s in js["syms"] if s in _bars]
    if len(have) < 0.9 * len(js["syms"]) and not _liquid["busy"]:       # the list is there but not the prices: fetch them aside
        _liquid["busy"] = True

        def fill():
            BG.set(True)
            try:
                daily_bars(js["syms"])
                _save_bars(force=True)                       # a restart then only tops them up
            finally:
                _liquid["busy"] = False
        threading.Thread(target=fill, daemon=True).start()
    return have                                              # the page never waits for a thousand price histories


def build_overview(days: int) -> dict:
    w = window(days)
    watch = load_watch_stocks()
    act = cache.get("actives", 600, lambda: sorted({x["symbol"] for by in ("volume", "trades") for x in
                    ((api.get(f"{DATA}/v1beta1/screener/stocks/most-actives", {"by": by, "top": 100}) or {}).get("most_actives", []))}))
    universe = sorted(set(act) | set(POPULAR) | set(watch) | set(INDEXES) | set(liquid_stocks()))
    bars = daily_bars(universe)
    ms = {s: m for s, df in bars.items() if (m := metrics(s, df, w))}

    stocks = [m for s, m in ms.items() if not is_fund(s) and m["price"] >= 5 and m["dv20"] >= 50e6]
    gainers = sorted((m for m in stocks if m["chg"] > 0.0005), key=lambda m: -m["chg"])[:12]
    losers = sorted((m for m in stocks if m["chg"] < -0.0005), key=lambda m: m["chg"])[:12]

    news_syms = sorted(set(POPULAR) | set(watch) | {m["sym"] for m in gainers + losers})
    items = [c for n in fetch_news(news_syms, w["since"], days) if (c := dict(classify(n), source=publisher(n.get("url"))))["symbols"]]   # what the lean score uses
    # More stories for the stocks people look at: Yahoo's latest for the watchlist and the window's biggest movers
    # (added 2026-12-01; Alpaca's feed had 1 TSLA headline in the 24 hours Yahoo had 65).
    extra_syms = list(dict.fromkeys(watch + [m["sym"] for m in gainers[:8] + losers[:8]]))[:30]
    since_s = w["since"].astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    newest = max(0, NEWS_SLICES.get(days, (5, 0))[0] - 1)
    extra = []
    for s, got in zip(extra_syms, io_pool.map(lambda s: yahoo_cached(s), extra_syms)):     # stories tagged with the stock
        extra += [dict(x, _slice=newest) for x in got if (x.get("created_at") or "") >= since_s and s in (x.get("symbols") or [])]
    have = {re.sub(r"[^a-z0-9]+", " ", n["headline"].lower()).strip()[:80] for n in items}
    items_all = items + [c for x in merge_news(extra)
                         if re.sub(r"[^a-z0-9]+", " ", x["headline"].lower()).strip()[:80] not in have
                         and (c := dict(classify(x), source=x.get("source")))["symbols"]]   # no stock named: not shown
    items_all.sort(key=lambda n: n.get("time") or "", reverse=True)

    cand = {m["sym"]: m for m in stocks if m["sym"] in set(POPULAR) | set(watch) | {x["sym"] for x in gainers + losers}}
    for s in watch:
        if s in ms:
            cand[s] = ms[s]
    leans = {s: lean(m, items) for s, m in cand.items()}
    scored = [s for s in cand if not is_fund(s)]          # ties: the stock with more positive (negative) headlines first
    up = [dict(cand[s], **leans[s]) for s in sorted(scored, key=lambda s: (-leans[s]["score"], -leans[s]["pos"], s))
          if leans[s]["score"] >= 2][:10]
    down = [dict(cand[s], **leans[s]) for s in sorted(scored, key=lambda s: (leans[s]["score"], -leans[s]["neg"], s))
            if leans[s]["score"] <= -2][:10]

    # The Headlines card: the biggest stories ("main"), plus every story about the watchlist ("w") for its Watchlist view.
    picked, wset = spread([n for n in items_all if n["big"] or n["tone"]], 120 if days <= 7 else 200), set(watch)
    ids = {id(n) for n in picked}
    mine = [n for n in items_all if id(n) not in ids and wset & set(n["symbols"])][:300]
    feed = []
    for n in sorted(picked + mine, key=lambda n: n.get("time") or "", reverse=True):
        x = dict(n, main=id(n) in ids, w=bool(wset & set(n["symbols"])))
        x["stocks"] = [{"sym": s, "chg": ms[s]["chg"]} for s in n["symbols"] if s in ms][:4]
        feed.append(x)

    wl = []
    for s in watch:
        m = ms.get(s)
        latest = next((n for n in items_all if s in n["symbols"]), None)
        wl.append(dict(m or {"sym": s, "name": name_of(s)}, **(leans.get(s) or {"score": None, "why": []}),
                       latest=latest, fund=is_fund(s)))
    for s in load_watch():                                   # watched coins (2026-12-03)
        if s in COINS:
            try:
                wl.append(coin_row(s, days))
            except Exception:
                wl.append({"sym": s, "name": COINS[s]["name"], "crypto": True, "score": None, "why": []})

    ed, guess = earnings_now(), earnings_estimated()
    today = datetime.now(NY).date()
    earn = []
    for s, d in sorted(ed.items(), key=lambda kv: kv[1]):
        d = date.fromisoformat(d)
        if d <= today + timedelta(days=30):
            m = ms.get(s) or metrics(s, daily_bars([s]).get(s), w)
            earn.append({"sym": s, "name": name_of(s), "date": d.isoformat(), "est": s in guess, "refn": m["refn"] if m else None, "price": m["price"] if m else None,
                         "chg": m["chg"] if m else None})

    with_about(wl + gainers + losers + up + down + earn)
    ck = clock()
    return {"days": days, "sessions": w["k"], "last": w["last"].isoformat(), "since": w["since"].isoformat(),
            "news_from": news_from(w["since"]).isoformat(),
            "updated": datetime.now(NY).isoformat(), "open": ck.get("is_open"), "next_open": ck.get("next_open"),
            "indexes": [ms.get(s) for s in INDEXES if ms.get(s)], "watch": wl, "gainers": gainers, "losers": losers,
            "up": up, "down": down, "feed": feed, "earnings": earn, "news_count": len(items_all)}


@app.get("/api/moves")
@priority(1.5)
def moves(symbols: str, days: int = 7):
    """Expected move over the window for each symbol (from ~1-month implied volatility)."""
    syms = [s.strip().upper() for s in symbols.split(",") if s.strip() and s.strip().upper() not in COINS][:80]
    bars = daily_bars(syms)
    k = SESSIONS.get(days, 5)

    def one(s):
        df = bars.get(s)
        if df is None or df.empty:
            return s, None
        spot = float(df["c"].iloc[-1])
        iv = month_iv(s, spot)
        em = expected_move(iv, k)
        return s, ({"iv": iv, "em": em, "lo": spot * max(0, 1 - em), "hi": spot * (1 + em), "price": spot} if em else None)
    return dict(pool.map(one, syms))


@app.get("/api/earnings_moves")
@priority(1.5)
def earnings_moves(symbols: str):
    """Expected move to the first Friday expiry after each report (includes the report)."""
    ed = earnings_now()
    syms = [s for s in symbols.split(",") if s in ed][:40]
    bars = daily_bars(syms)

    def one(s):
        df = bars.get(s)
        if df is None or df.empty:
            return s, None
        spot = float(df["c"].iloc[-1])
        d = date.fromisoformat(ed[s])
        for exp in fridays_near(d + timedelta(days=(4 - d.weekday()) % 7)):
            if exp < d:
                continue
            iv = iv_at(s, exp, spot)
            if iv:
                em = expected_move(iv, sessions_until(exp))
                return s, {"em": em, "price": spot, "lo": spot * max(0, 1 - em), "hi": spot * (1 + em), "expiry": exp.isoformat()}
        return s, None
    return dict(pool.map(one, syms))


@app.get("/api/watchlist")
def get_watch():
    return load_watch()


@app.get("/api/watchlist/names")
def watch_names():
    """The watchlist with company names, for the stock page's watchlist panel (2026-12-01)."""
    return [{"sym": x, "name": COINS[x]["name"] if x in COINS else name_of(x)} for x in load_watch()]


@app.post("/api/watchlist/{sym}")
def add_watch(sym: str):
    sym = sym.strip().upper()
    if sym not in assets() and sym not in COINS:
        raise HTTPException(404, f"{sym} isn't a US-listed stock or fund that Alpaca knows.")
    w = load_watch()
    if sym not in w:
        w.append(sym)
        save_watch(w)
        forget_overviews()
        if sym not in COINS:
            pool.submit(add_earnings, sym)
    return w


def add_earnings(sym: str) -> None:
    """Put a newly watched stock's report date on today's earnings calendar."""
    today = datetime.now(NY).date()
    if ("earn", today) not in cache.d or sym in earnings_dates():
        return
    d = next_earnings(sym, 45)
    full = cache.d[("earn", today)][1]
    if d:
        full[sym] = d
    else:
        full.setdefault("_none", []).append(sym)
    earnings_file().write_text(json.dumps(full), encoding="utf-8")


@app.delete("/api/watchlist/{sym}")
def del_watch(sym: str):
    w = [s for s in load_watch() if s != sym.strip().upper()]
    save_watch(w)
    forget_overviews()
    return w


@app.get("/api/search")
def search(q: str):
    q = q.strip().upper()
    if not q:
        return []
    a = assets()
    exact = [s for s in a if s == q]
    pre = sorted([s for s in a if s.startswith(q) and s != q], key=len)[:6]
    byname = [s for s, v in a.items() if q in v["name"].upper() and s not in pre and s not in exact][:6]
    coins = [k for k, c in COINS.items() if q in (k, c["short"]) or c["short"].startswith(q) or c["name"].upper().startswith(q)
             or (len(q) >= 3 and q in c["name"].upper())]                   # coins first (2026-12-03)
    found = [{"sym": k, "label": COINS[k]["short"], "name": COINS[k]["name"] + " · crypto"} for k in coins]
    return found + [{"sym": s, "name": a[s]["name"]} for s in (exact + pre + byname)[:10 - len(found)]]


@app.get("/api/stock/{sym}")
@crit
def stock(sym: str, days: int = 30):
    sym = sym.strip().upper()
    if sym not in assets():
        raise HTTPException(404, f"Unknown symbol {sym}")
    if days not in SESSIONS:
        days = 30
    w = window(days)
    df = daily_bars([sym]).get(sym)
    if df is None or df.empty:
        raise HTTPException(404, f"No prices for {sym}")
    df = no_false_prints(sym, df)
    m = metrics(sym, df, w) or {}
    c = df["c"]
    perf = {}
    perf_ref = {}                                            # the closes they count from, so the page can follow the live price
    for label, k in (("1D", 1), ("1W", 5), ("1M", 21), ("3M", 63), ("1Y", 252)):
        if len(c) > k:
            perf[label] = float(c.iloc[-1] / c.iloc[-1 - k] - 1)
            perf_ref[label] = [float(c.iloc[-1 - k]), float(c.iloc[-k])]
    ytd = c[[d.year < c.index[-1].year for d in c.index]]
    if len(ytd):
        perf["YTD"] = float(c.iloc[-1] / ytd.iloc[-1] - 1)
        perf_ref["YTD"] = [float(ytd.iloc[-1])] * 2
    fund = is_fund(sym)
    today = datetime.now(NY).date()
    spot = float(c.iloc[-1])
    news_job = pool.submit(fetch_news, [sym], w["since"], days, 0.6)
    iv_job = io_pool.submit(month_iv, sym, float(c.iloc[-1]))                   # in parallel with the headlines
    earn_job = None if fund or sym in earnings_now() else pool.submit(
        lambda: cache.get(("ne", sym, today), 6 * 3600, lambda: next_earnings(sym)))

    miv = iv_job.result()
    items = [dict(classify(n), source=publisher(n.get("url"))) for n in news_job.result()]
    if fund:                                                 # fund tickers collide with foreign listings (QQQ = Questcorp Mining)
        items = [n for n in items if re.search(rf"\b{re.escape(sym)}\b|\bETF\b|\bfund\b", n["headline"], re.I)]
    l = lean(m, items, detail=True) if m else {"score": None, "why": []}
    ed, earn_wait = earnings_now().get(sym), False
    if not ed and earn_job:
        try:                                                 # Yahoo can take 15 s right after a restart: don't hold the page
            ed = earn_job.result(timeout=4)
        except Exception:
            earn_wait = True
    return {"sym": sym, "name": name_of(sym), "fund": fund, "price": spot, "chg": m.get("chg"), "refn": m.get("refn"), "days": days, "perf_ref": perf_ref,
            "earnings_est": sym in earnings_estimated(),
            "news_from": news_from(w["since"]).isoformat(),
            "since": w["since"].isoformat(), "perf": perf, "hi52": m.get("hi52"), "lo52": m.get("lo52"),
            "sma50": m.get("sma50"), "sma200": m.get("sma200"), "dv20": m.get("dv20"), "earnings": ed,
            "lean": l, "em": expected_move(miv, w["k"]), "iv": miv,
            "watched": sym in load_watch(), "last": w["last"].isoformat(), "earnings_pending": earn_wait}


@app.get("/api/term/{sym}")
@priority(1.2)
def term(sym: str):
    """Expected move by expiry (the stock page's option card; split out of /api/stock on 2026-12-01 to speed it up)."""
    sym = sym.strip().upper()
    df = daily_bars([sym]).get(sym)
    if df is None or df.empty:
        raise HTTPException(404, f"No prices for {sym}")
    spot, today = float(df["c"].iloc[-1]), datetime.now(NY).date()

    def horizon(h):                                          # each horizon tries the nearest Fridays in turn
        label, dd = h
        for exp in fridays_near(today + timedelta(days=dd)):
            iv = iv_at(sym, exp, spot)
            if iv:
                em = expected_move(iv, sessions_until(exp))
                return {"label": label, "expiry": exp.isoformat(), "iv": iv, "em": em, "price": spot, "lo": spot * max(0, 1 - em), "hi": spot * (1 + em)}
        return None
    out, seen = [], set()
    for x in io_pool.map(horizon, (("~1 week", 7), ("~2 weeks", 14), ("~1 month", 30), ("~2 months", 60), ("~3 months", 91))):
        if x and x["expiry"] not in seen:
            seen.add(x["expiry"])
            out.append(x)
    return out


def yahoo_cached(sym: str) -> list[dict]:
    try:
        return cache.get(("ynews", sym), 180, lambda: yahoo_news(yahoo_sym(sym)))
    except Exception:
        return []


NASDAQ_REST = [0.0]                                          # after a failure, no waiting for Nasdaq.com until this time


def nasdaq_cached(sym: str) -> list[dict]:
    if time.time() < NASDAQ_REST[0]:
        return []
    try:
        return cache.get(("nnews", sym), 600, lambda: nasdaq_news(sym))
    except Exception:
        NASDAQ_REST[0] = time.time() + 300
        return []


@app.get("/api/news/{sym}")
@priority(1.4)
def stock_news(sym: str, days: int = 30):
    """Headlines for one stock from Alpaca's news feed, Yahoo Finance and Nasdaq.com, repeats removed (2026-12-01)."""
    sym = sym.strip().upper()
    if days not in SESSIONS:
        days = 30
    w = window(days)
    jobs = [io_pool.submit(fetch_news, [sym], w["since"], days, 0.6), io_pool.submit(yahoo_cached, sym),
            io_pool.submit(nasdaq_cached, sym)]
    got = []
    for j in jobs:
        try:
            got.append(j.result(timeout=30))
        except Exception:
            got.append([])
    since_s = w["since"].astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    fund = is_fund(sym)
    known = assets()
    out = []
    for n in merge_news(*got):
        if (n.get("created_at") or "") < since_s:
            continue
        tags = n.get("symbols") or []
        if fund:                                             # a fund: tagged with it or naming it, as an ETF or fund
            if sym not in tags and (tags or not re.search(rf"\b{re.escape(sym)}\b", n.get("headline") or "")):
                continue
            if not re.search(rf"\b{re.escape(sym)}\b|\bETF\b|\bfund\b", n["headline"], re.I):
                continue                                     # fund tickers collide with foreign listings (QQQ = Questcorp Mining)
        elif not names_index().names_it(n.get("headline") or "", sym):
            continue                                         # a stock: only headlines that name it (2026-12-06)
        c = classify(n)
        c["symbols"] = [s for s in c.get("symbols") or [] if s in known or s in INDEX_ETF]   # no private (.PVT), foreign
        c["tone"] = tone_of(c, sym)
        c["source"] = n.get("source") if n.get("via") else publisher(n.get("url"))
        c["via"], c["approx"], c["video"] = n.get("via") or "Alpaca", bool(n.get("approx")), bool(n.get("video"))
        out.append(c)
    by = {}
    for c in out:
        by[c["via"]] = by.get(c["via"], 0) + 1
    return {"sym": sym, "days": days, "since": w["since"].isoformat(), "news_from": news_from(w["since"]).isoformat(),
            "items": out[:400], "total": len(out), "by_source": by}


INTRADAY_TF = {"1D": ["1Min", "5Min", "15Min"], "5D": ["15Min", "30Min", "1Hour"]}
TF_MIN = {"1Min": 1, "5Min": 5, "15Min": 15, "30Min": 30, "1Hour": 60}


@app.get("/api/bars/{sym}")
@crit
def bars(sym: str, range: str = "1Y", tf: str = "", ext: int = 0):
    """Price bars for the chart. Intraday ranges take an interval (`tf`) and `ext=1` adds pre-market (from 4 am) and
    after-hours (to 8 pm) trading (both added 2026-12-01), and since 2026-12-03 the overnight session (8 pm - 4 am),
    with each intraday day running 8 pm to 8 pm."""
    sym = sym.strip().upper()
    now = datetime.now(timezone.utc) - timedelta(minutes=16)
    # 1M / 6M / 1Y share one daily series long enough for a 200-day average; the page zooms it
    frame, start = {"1D": ("5Min", 6), "5D": ("30Min", 12), "1M": ("1Day", 700), "6M": ("1Day", 700),
                    "1Y": ("1Day", 700), "5Y": ("1Week", 365 * 5 + 300)}.get(range, ("1Day", 700))
    intraday = range in ("1D", "5D")
    if intraday and tf in INTRADAY_TF[range]:
        frame = tf
    ext = 1 if (ext and intraday) else 0

    def load():
        out, token = [], None
        while True:
            q = {"symbols": sym, "timeframe": frame, "start": iso(now - timedelta(days=start)), "end": iso(now),
                 "limit": 10000, "adjustment": "split", "feed": "sip"}
            if token:
                q["page_token"] = token
            js = api.get(f"{DATA}/v2/stocks/bars", q) or {}
            out += (js.get("bars") or {}).get(sym, [])
            token = js.get("next_page_token")
            if not token:
                return out
    rows = cache.get(("bars", sym, range, frame), 120, load)
    if frame == "1Day" and rows:
        ex = day_extremes(sym)

        def true_bar(r):
            h, l = ex.get(pd.Timestamp(r["t"]).tz_convert(NY).date(), (r["h"], r["l"]))
            return dict(r, h=max(h, r["o"], r["c"]) if r["h"] > h * 1.01 else r["h"], l=min(l, r["o"], r["c"]) if r["l"] < l * 0.99 else r["l"])
        rows = rows[:-6] + [true_bar(r) for r in rows[-6:]]
    if not rows:
        raise HTTPException(404, f"No prices for {sym}")
    stamped = [(pd.Timestamp(r["t"]).tz_convert(NY), r) for r in rows]
    mins = lambda t_: t_.hour * 60 + t_.minute
    tdate = lambda t_: (t_ + timedelta(hours=4)).date()      # a trading day runs 8 pm to 8 pm (the overnight session
                                                             # belongs to the next day)
    if intraday and ext:
        # Overnight bars (2026-12-03): the SIP carries the exchanges' overnight session from 2026-12-06; Blue Ocean (an
        # ATS: feed=boats, 15 minutes late on the free plan) trades it already and fills any 8 pm - 4 am bar the SIP lacks.
        def load_boats():
            js = api.get(f"{DATA}/v2/stocks/bars", {"symbols": sym, "timeframe": frame, "start": iso(now - timedelta(days=start)),
                                                    "end": iso(now), "limit": 10000, "adjustment": "split", "feed": "boats"}) or {}
            return (js.get("bars") or {}).get(sym, [])
        try:
            have = {t_ for t_, _ in stamped}
            for r in cache.get(("boats", sym, range, frame), 120, load_boats):
                tt = pd.Timestamp(r["t"]).tz_convert(NY)
                if (mins(tt) >= 1200 or mins(tt) < 240) and tt not in have:
                    stamped.append((tt, dict(r, boats=1)))
            stamped.sort(key=lambda x: x[0])
        except Exception:
            pass
    lo_min, hi_min = (240, 1200) if ext else (570, 960)          # IEX's hours with extended hours on, else 9:30-16:00
    warm = set()
    if intraday:
        step_min = TF_MIN.get(frame, 5)                      # keep bars that overlap the session (hourly bars start on the hour)
        if not ext:
            stamped = [(t_, r) for t_, r in stamped if lo_min < mins(t_) + step_min and mins(t_) < hi_min]
        days_all = sorted({tdate(t_) for t_, _ in stamped})
        n = 1 if range == "1D" else 5
        keep = days_all[-n:]
        if ext and range == "1D" and len(days_all) > 1 and not any(
                tdate(t_) == days_all[-1] and 570 <= mins(t_) < 960 for t_, _ in stamped):
            keep = days_all[-2:]                             # the new day is only overnight so far: show the day before too
        warm = set(days_all[-len(keep) - 1:-len(keep)])      # one session before ("w", not drawn)
        stamped = [(t_, r) for t_, r in stamped if tdate(t_) in set(keep) | warm]
        # The full-market bars stop ~16 minutes back (free plan); fill the gap with real-time IEX bars ("iex": partial
        # volume, IEX's own trades only).
        step = timedelta(minutes=TF_MIN.get(frame, 5))
        sip_end = (datetime.now(timezone.utc) - timedelta(minutes=16)).astimezone(NY)
        stamped = [(t_, r) for t_, r in stamped if t_ + step <= sip_end or tdate(t_) in warm]
        if stamped and stamped[-1][0].date() == datetime.now(NY).date():
            fill_from = stamped[-1][0] + step

            def load_iex():
                js = api.get(f"{DATA}/v2/stocks/bars", {"symbols": sym, "timeframe": frame, "start": iso(fill_from),
                                                        "end": iso(datetime.now(timezone.utc)), "limit": 1000,
                                                        "adjustment": "split", "feed": "iex"}) or {}
                return (js.get("bars") or {}).get(sym, [])
            try:
                for r in cache.get(("iexbars", sym, range, frame), 15, load_iex):
                    tt = pd.Timestamp(r["t"]).tz_convert(NY)
                    if tt >= fill_from and lo_min < tt.hour * 60 + tt.minute + step_min and tt.hour * 60 + tt.minute < hi_min:
                        stamped.append((tt, dict(r, iex=1)))
            except Exception:
                pass
    out = []
    for t_, r in stamped:
        # the chart's time axis is UTC: shift intraday stamps so it reads New York time
        ts = int((t_.tz_localize(None) - pd.Timestamp("1970-01-01")).total_seconds())
        row = {"time": ts if intraday else t_.strftime("%Y-%m-%d"), "open": r["o"], "high": r["h"],
               "low": r["l"], "close": r["c"], "volume": r["v"]}
        if warm and tdate(t_) in warm:
            row["w"] = 1
        if r.get("iex"):
            row["iex"] = 1
        if r.get("boats"):
            row["o"] = 1                                     # an overnight bar from Blue Ocean
        if intraday and (t_.hour * 60 + t_.minute + TF_MIN.get(frame, 5) <= 570 or t_.hour * 60 + t_.minute >= 960):
            row["x"] = 1                                     # pre-market or after hours
        out.append(row)
    return out


# ----------------------------------------------------------------------------- market details (2026-12-01)
# Market details, financials and an earnings chart, as on a broker's stock page, plus live quotes.
def yinfo(sym: str) -> dict:
    """The few Yahoo fields the details card uses (12-hour cache)."""
    keep = ("marketCap", "sharesOutstanding", "impliedSharesOutstanding", "financialCurrency", "trailingPE", "forwardPE", "trailingEps", "forwardEps", "dividendRate",
            "beta", "averageVolume", "quoteType", "currency", "totalRevenue", "profitMargins", "bookValue",
            "fundFamily", "totalAssets", "netExpenseRatio", "yield", "beta3Year",             # these five: funds
            "firstTradeDateMilliseconds", "firstTradeDateEpochUtc")                           # when it listed

    def load():
        import yfinance as yf
        i = yf.Ticker(yahoo_sym(sym)).info or {}
        out = {k: i.get(k) for k in keep}
        # Yahoo's sharesOutstanding is one share class: Dell's market cap came out at half of what it is (2026-12-22)
        out["sharesOutstanding"] = i.get("impliedSharesOutstanding") or i.get("sharesOutstanding")
        if not i.get("quoteType"):
            raise LookupError("Yahoo gave no figures")     # not kept: asked again next time
        return out
    try:
        return cache.get(("yinfo", sym), 12 * 3600, load)
    except Exception:
        return {}


def revenue_series(sym: str) -> dict:
    """Quarterly revenue (the last 8), the quarters' end dates, and revenue and net income over the last 4 quarters."""
    def load():
        import yfinance as yf
        tk, out, nxt, periods, ttm_rev, ttm_ni = yf.Ticker(yahoo_sym(sym)), [], None, [], None, None
        try:
            q = tk.quarterly_income_stmt
            if q is not None and not q.empty:
                periods = sorted(pd.Timestamp(c).date().isoformat() for c in q.columns)
            # Yahoo left out its "Total Revenue" row in December 2026; "Operating Revenue" is the same for most companies
            total = next((r for r in ("Total Revenue", "Operating Revenue") if q is not None and r in q.index), None)
            if total:
                s = q.loc[total].dropna().sort_index()
                out = [{"period": pd.Timestamp(d).date().isoformat(), "rev": float(v)} for d, v in s.tail(8).items()]
                if "Net Income" in q.index:                       # profit margin over the last 4 quarters (2026-12-06)
                    both = pd.DataFrame({"r": q.loc[total], "n": q.loc["Net Income"]}).dropna().sort_index().tail(4)
                    if len(both) == 4:
                        ttm_rev, ttm_ni = float(both["r"].sum()), float(both["n"].sum())
        except Exception:
            pass
        try:
            r = tk.revenue_estimate
            if r is not None and "0q" in r.index:
                nxt = num(r.loc["0q", "avg"])
        except Exception:
            pass
        got = {"q": out, "next_est": nxt, "periods": periods, "ttm_rev": ttm_rev, "ttm_ni": ttm_ni}
        if not out:
            raise LookupError(got)                           # nothing came: not kept for half a day, asked again in 10 minutes
        return got
    miss = cache.d.get(("rev0", sym))
    if miss and time.time() - miss[0] < 600:
        return miss[1]
    try:
        return cache.get(("rev", sym), 12 * 3600, load)
    except LookupError as e:
        with cache.lock:
            cache.d[("rev0", sym)] = (time.time(), e.args[0])
        return e.args[0]
    except Exception:
        return {"q": [], "next_est": None, "periods": []}


def listed_on(sym: str) -> date | None:
    """The day the stock first traded (Yahoo)."""
    f = yinfo(sym)
    ms = f.get("firstTradeDateMilliseconds") or (f.get("firstTradeDateEpochUtc") or 0) * 1000
    try:
        return datetime.fromtimestamp(ms / 1000, NY).date() if ms else None
    except (OverflowError, OSError, ValueError):
        return None


def before_listing(report_day: date, periods: list[str], listed: date | None) -> bool:
    """True when more than a month of the reported quarter came before the stock listed (2026-12-06). The company then
    had far fewer shares, so its earnings per share can't be compared with analysts' estimates, which use today's count:
    Kailera (KLRA, listed 2026-04-17) reported a loss of $3,650 a share for 2026's first quarter, on 21,607 shares."""
    if not listed:
        return False
    ends = [e for p in periods if (e := date.fromisoformat(p)) < report_day and (report_day - e).days <= 120]
    if ends:
        end = max(ends)
    else:                                                    # no statement: the calendar quarter before the report
        d = report_day - timedelta(days=15)
        qm = (d.month - 1) // 3 * 3
        end = date(d.year - 1, 12, 31) if qm == 0 else date(d.year, qm + 1, 1) - timedelta(days=1)
    return listed > end - timedelta(days=91) + timedelta(days=30)


@app.get("/api/details/{sym}")
@priority(0.5)
def details(sym: str):
    """Market details (open, high, low, volume, averages, 52 weeks, exchange), financials (market cap, shares, P/E,
    EPS, dividend, beta) and the last 8 quarters' earnings per share and revenue, estimate vs actual."""
    sym = sym.strip().upper()
    df = daily_bars([sym]).get(sym)
    if df is None or df.empty:
        raise HTTPException(404, f"No prices for {sym}")
    df = no_false_prints(sym, df)
    today = datetime.now(NY).date()
    has_today = df.index[-1] == today
    bar = df.iloc[-1]
    prev = float(df["c"].iloc[-2] if has_today else df["c"].iloc[-1])
    past, yr = df.iloc[:-1] if has_today else df, last_52_weeks(df)
    asset = cache.get(("asset", sym), 24 * 3600, lambda: api.get(f"{TRADE}/assets/{sym}") or {})
    eps, fund = [], is_fund(sym)
    fin = dict(yinfo(sym))
    rs = revenue_series(sym) if not fund else {"q": [], "next_est": None, "periods": []}
    listed = listed_on(sym)
    fin["listed"] = listed.isoformat() if listed else None
    if not fund and not fin.get("profitMargins"):            # Yahoo gives 0.0 when it has no figure (2026-12-06):
        r_, n_ = rs.get("ttm_rev"), rs.get("ttm_ni")        # QBTS showed 0.0% while losing far more than its revenue
        fin["profitMargins"] = n_ / r_ if r_ and n_ is not None else None
    if not fund:
        try:
            reps = cache.get(("ereps", sym), 6 * 3600, lambda: earnings_reports(sym))
        except Exception:
            reps = []
        now_iso = datetime.now(NY).isoformat()
        done = sorted([r for r in reps if r.get("eps") is not None], key=lambda r: r["time"])[-8:]
        ahead = sorted([r for r in reps if r.get("eps") is None and r["time"] >= now_iso], key=lambda r: r["time"])[:1]
        eps = [{"date": r["time"][:10], "est": r.get("est"), "eps": r.get("eps"), "surprise": r.get("surprise"),
                "listing": r.get("eps") is not None and before_listing(date.fromisoformat(r["time"][:10]), rs.get("periods") or [], listed)}
               for r in done + ahead]
    # Yahoo's quarterly statements can miss the quarter just reported, while its 12-month revenue has it: the difference is
    # that quarter (Micron's quarter to November 2026: $63.61B, as announced). Only when a report has come out since the last one.
    q4, ttm = list(rs.get("q") or []), num(fin.get("totalRevenue"))
    told = max((r["date"] for r in eps if r.get("eps") is not None), default=None)
    if len(q4) >= 4 and ttm and told and (date.fromisoformat(told) - (end := date.fromisoformat(q4[-1]["period"]))).days > 75:
        new = ttm - sum(x["rev"] for x in q4[-3:])
        if 0.4 < new / q4[-1]["rev"] < 2.5 and abs(ttm / sum(x["rev"] for x in q4[-4:]) - 1) > 0.002:
            nxt_end = (pd.Timestamp(end) + pd.offsets.MonthEnd(3)).date()
            q4 = (q4 + [{"period": nxt_end.isoformat(), "rev": new, "worked": True}])[-8:]
    return clean({"sym": sym, "exchange": asset.get("exchange"), "name": asset.get("name") or name_of(sym),
                  "fractionable": asset.get("fractionable"), "today": bool(has_today),
                  "open": float(bar["o"]) if has_today else None, "high": float(bar["h"]) if has_today else None,
                  "low": float(bar["l"]) if has_today else None, "volume": float(bar["v"]) if has_today else None,
                  "prev_close": prev, "last_close": float(df["c"].iloc[-1]),
                  "avg_volume": float(past["v"].tail(30).mean()), "hi52": float(yr["h"].max()),
                  "lo52": float(yr["l"].min()), "fund": fund, "fin": fin,
                  "eps": eps, "revenue": {"q": q4, "next_est": rs.get("next_est")}})


@app.get("/api/quote/{sym}")
@crit
def quote(sym: str):
    """Live bid and ask with sizes, and the last sale, from IEX (refreshed at most every 2 seconds)."""
    sym = sym.strip().upper()

    def load():
        js = api.get(f"{DATA}/v2/stocks/snapshots", {"symbols": sym, "feed": "iex"}) or {}
        x = js.get(sym) or {}
        q, tr = x.get("latestQuote") or {}, x.get("latestTrade") or {}
        return {"bid": num(q.get("bp")) or None, "bid_size": q.get("bs"), "ask": num(q.get("ap")) or None,
                "ask_size": q.get("as"), "quote_t": q.get("t"), "last": num(tr.get("p")), "last_size": tr.get("s"),
                "trade_t": tr.get("t")}
    return dict(cache.get(("quote", sym), 2, load), session=session_now())


# ----------------------------------------------------------------------------- insider filings
OI_URL = "http://openinsider.com/screener"
OI_UA = {"User-Agent": "StockAnalysisDashboard/1.0"}
OI_BASE = {"s": "", "o": "", "pl": "", "ph": "", "ll": "", "lh": "", "fd": "-1", "fdr": "", "td": "0", "tdr": "",
           "fdlyl": "", "fdlyh": "", "daysago": "", "xp": "", "xs": "", "vl": "", "vh": "", "ocl": "", "och": "",
           "sic1": "-1", "sicl": "100", "sich": "9999", "grp": "0", "nfl": "", "nfh": "", "nil": "", "nih": "", "nol": "",
           "noh": "", "v2l": "", "v2h": "", "oc2l": "", "oc2h": "", "sortcol": "0", "cnt": "5000", "page": "1"}
# Filled in from results/insider_backtest.txt (scripts/insider_backtest.py).
INSIDER_NOTE = ("Checked on past prices (scripts\\insider_backtest.py, run 23 Nov 2026): 150,305 officer and director "
                "purchases filed Jan 2016 - Nov 2026. Buying at the first close after the filing and holding 1 week to "
                "6 months did not beat similar stocks after costs in any of 32 versions (any buy, $100K+, CEO/CFO, "
                "3+ insiders; large and small companies). Example: stocks trading $20M+ a day, 1 month after a buy: "
                "+0.12% vs the average liquid stock, ahead 49% of the time. This shows who is buying, not a signal.")


def _money(x) -> float:
    try:
        return float(str(x).replace("$", "").replace(",", "").replace("+", ""))
    except ValueError:
        return float("nan")


_oi_pause = [0.0]                                            # OpenInsider is a free site: back off when it stops answering


class SourceDown(RuntimeError):
    pass


def openinsider(params: dict, ttl: float = 3600) -> pd.DataFrame:
    """Insider trades from OpenInsider's screener (it republishes SEC Form 4 filings), all pages.
    Cached for an hour; after a failure no request is sent for 10 minutes."""
    key = ("oi", tuple(sorted(params.items())))

    def load():
        if time.time() < _oi_pause[0]:
            raise SourceDown("OpenInsider isn't responding at the moment; trying again in a few minutes.")
        parts, page = [], 1
        while page <= 6:
            try:
                r = requests.get(OI_URL, params=dict(OI_BASE, **params, page=str(page)), headers=OI_UA, timeout=(5, 60))
                r.raise_for_status()
            except requests.RequestException:
                _oi_pause[0] = time.time() + 600
                raise SourceDown("OpenInsider isn't responding at the moment; trying again in a few minutes.")
            tables = [t for t in pd.read_html(io.StringIO(r.text)) if t.shape[1] >= 15
                      and "Ticker" in "".join(map(str, t.columns))] if "<table" in r.text else []
            t = tables[0] if tables else pd.DataFrame()
            parts.append(t)
            if len(t) < 5000:
                break
            page += 1
            time.sleep(1)
        df = pd.concat(parts, ignore_index=True)
        if df.empty:
            return pd.DataFrame(columns=["filed", "traded", "ticker", "company", "insider", "title", "type", "price",
                                         "qty", "value", "flags"])
        df.columns = [str(c).replace("\xa0", " ").strip() for c in df.columns]
        df = df.rename(columns={"Filing Date": "filed", "Trade Date": "traded", "Ticker": "ticker",
                                "Company Name": "company", "Insider Name": "insider", "Title": "title",
                                "Trade Type": "type", "Price": "price", "Qty": "qty", "Value": "value", "X": "flags"})
        for c in ("price", "value", "qty"):
            df[c] = df[c].map(_money)
        for c in ("ticker", "company", "insider", "title", "type", "flags"):
            df[c] = df[c].astype(str).replace("nan", "") if c in df.columns else ""
        df["filed"] = pd.to_datetime(df["filed"], errors="coerce")
        bad = (df["value"].abs() >= 2_147_483_000) | (df["qty"].abs() >= 2_147_483_000)   # 32-bit overflow, e.g. a "$2.1B" SHMD buy
        return df[~bad].dropna(subset=["filed"])
    return cache.get(key, ttl, load)


def since_filing(syms: list[str], first: dict) -> dict:
    """Price now, change since the close on the filing day, and average daily dollar volume."""
    bars = daily_bars(sorted(set(syms)))
    out = {}
    for s in syms:
        df = bars.get(s)
        if df is None or df.empty:
            continue
        c = df["c"]
        ref = c[c.index <= first[s].date()]
        out[s] = {"price": float(c.iloc[-1]), "since": float(c.iloc[-1] / ref.iloc[-1] - 1) if len(ref) else None,
                  "dv20": float((c * df["v"]).tail(20).mean())}
    return out


@app.get("/api/insiders")
def insiders(days: int = 30):
    """The main page's insider card: served at once from memory or disk, rebuilt in the background after 30 minutes."""
    if days not in SESSIONS:
        days = 30
    return swr(("insiders", days), (2 * 3600 if days >= 90 else 30 * 60), lambda: insiders_build(days), f"insiders_{days}.json")[0]


ALL_TYPES = {k: "1" for k in ("xp", "xs", "xa", "xd", "xg", "xf", "xm", "xx", "xc", "xw")}   # every Form 4 code
TRADE_KIND = {"P": ("buy", "Buy"), "S": ("sale", "Sale"), "M": ("other", "Option exercise"), "X": ("other", "Option exercise"),
              "A": ("other", "Grant / award"), "G": ("other", "Gift"), "F": ("other", "Tax withholding"),
              "D": ("other", "Sale back to the company"), "C": ("other", "Conversion"), "W": ("other", "Inherited")}


def trade_kind(t: str) -> tuple[str, str]:
    """OpenInsider's trade type ("S - Sale+OE") as (buy / sale / other, plain words)."""
    t = str(t or "")
    side, label = TRADE_KIND.get(t[:1], ("other", t or "Other"))
    if side == "sale" and "OE" in t:
        label = "Sale (after option exercise)"
    return side, label


def insiders_build(days: int = 30):
    """Insider buys and sales filed in the window: every insider (officers, directors, 10% owners), stocks at $1+, one
    row per stock plus the latest filings one by one. Widened 2026-12-01 (it used to show officer and director purchases
    of $25K+ only); no minimum size up to 30 days, $25K+ for 90 days and $100K+ for a year, to keep the download small."""
    if days not in SESSIONS:
        days = 30
    w = window(days)
    a, b = w["since"].date(), datetime.now(NY).date()
    fdr = f"{a:%m/%d/%Y} - {b:%m/%d/%Y}"
    try:
        if days == 365:
            df = pd.concat([openinsider({"fdr": fdr, "xp": "1", "pl": "1", "vl": "100"}, ttl=2 * 3600),
                            openinsider({"fdr": fdr, "xs": "1", "pl": "1", "vl": "1000"}, ttl=2 * 3600)], ignore_index=True)
            size = "buys of $100K+, sales of $1M+"
        else:
            df = openinsider({"fdr": fdr, "xp": "1", "xs": "1", "pl": "1", "vl": "25" if days == 90 else ""},
                             ttl=2 * 3600 if days == 90 else 3600)
            size = "trades of $25K+" if days == 90 else ""
    except SourceDown as e:
        raise HTTPException(503, str(e))
    df = df[df["type"].str[:1].isin(["P", "S"]) & ~df["flags"].str.contains("E", na=False)
            & (df["filed"] >= pd.Timestamp(w["since"].replace(tzinfo=None)))].copy()
    df["side"] = ["buy" if x.startswith("P") else "sale" for x in df["type"]]
    df["v"] = df["value"].abs()
    df["off"] = df["title"].str.contains(OFFICER, na=False)
    df["ceo"] = df["title"].str.contains(CEO_CFO, na=False)
    stocks = []
    for tkr, g in df.groupby("ticker"):
        bu, sa = g[g["side"] == "buy"], g[g["side"] == "sale"]
        per = (g.assign(b=g["v"].where(g["side"] == "buy", 0.0), s=g["v"].where(g["side"] == "sale", 0.0))
               .groupby(["insider", "title"])[["b", "s"]].sum())
        per = per.assign(t=per["b"] + per["s"]).sort_values("t", ascending=False).reset_index()
        qb = bu["qty"].abs().sum()
        stocks.append({"sym": tkr, "name": name_of(tkr) or g["company"].iloc[-1],
                       "bought": num(bu["v"].sum()), "sold": num(sa["v"].sum()),
                       "buyers": int(bu["insider"].nunique()), "sellers": int(sa["insider"].nunique()),
                       "insiders": int(g["insider"].nunique()), "avg_buy": num(bu["v"].sum() / qb) if qb else None,
                       "ceo_buy": bool(bu["ceo"].any()), "ceo_sell": bool(sa["ceo"].any()),
                       "off_buy": bool(bu["off"].any()), "off_sell": bool(sa["off"].any()),
                       "first": g["filed"].min(), "last": g["filed"].max().isoformat(),
                       "who": [{"name": r.insider, "title": r.title, "b": num(r.b), "s": num(r.s)} for r in per.head(4).itertuples()]})
    keep = {r["sym"] for r in sorted(stocks, key=lambda r: -(r["bought"] or 0))[:150]} | \
           {r["sym"] for r in sorted(stocks, key=lambda r: -(r["sold"] or 0))[:150]}
    rows = [r for r in stocks if r["sym"] in keep]
    px = since_filing([r["sym"] for r in rows], {r["sym"]: r["first"] for r in rows})
    watch = set(load_watch())
    for r in rows:
        r.update(px.get(r["sym"], {}))
        r["first"] = r["first"].isoformat()
        r["watched"] = r["sym"] in watch
        # bigger than 30 days of all trading in the stock: a reporting error (SVRE showed a $3.1B "buy") or a private deal
        dv = r.get("dv20")
        r["suspect"] = bool(dv and max(r["bought"] or 0, r["sold"] or 0) > 30 * dv)
    dv_of = {r["sym"]: r.get("dv20") for r in rows}
    fl = df.sort_values("filed", ascending=False).head(500)
    owned = fl["Owned"].tolist() if "Owned" in fl.columns else [None] * len(fl)
    down = fl["ΔOwn"].astype(str).tolist() if "ΔOwn" in fl.columns else [""] * len(fl)
    each = [{"filed": f.filed.isoformat(), "sym": f.ticker, "insider": f.insider, "title": f.title, "side": f.side,
             "price": num(f.price), "qty": num(abs(f.qty)), "value": num(f.v), "owned": num(_money(o)) if o is not None else None,
             "dOwn": "" if d in ("nan", "None") else d, "ceo": bool(f.ceo), "off": bool(f.off), "watched": f.ticker in watch,
             "suspect": bool(dv_of.get(f.ticker) and f.v > 30 * dv_of[f.ticker])}
            for f, o, d in zip(fl.itertuples(), owned, down)]
    return {"days": days, "since": w["since"].isoformat(), "filings": int(len(df)), "buys": int((df["side"] == "buy").sum()),
            "sales": int((df["side"] == "sale").sum()), "stocks": int(df["ticker"].nunique()), "size": size,
            "rows": rows, "list": each, "note": INSIDER_NOTE}


def yahoo_insiders(sym: str) -> pd.DataFrame:
    """Fallback: Yahoo's insider list for one stock (trade dates; it can lag the filings by weeks)."""
    def load():
        import yfinance as yf
        d = yf.Ticker(sym).insider_transactions
        rows = []
        for r in (d.to_dict("records") if d is not None else []):
            text = str(r.get("Text") or "")
            kind = "P" if text.startswith("Purchase") else "S" if text.startswith("Sale") else None
            if not kind:
                continue
            m = re.search(r"at price ([\d.]+)(?:\s*-\s*([\d.]+))?", text)
            price = (float(m.group(1)) + float(m.group(2) or m.group(1))) / 2 if m else None
            rows.append({"filed": pd.Timestamp(r.get("Start Date")), "traded": str(r.get("Start Date"))[:10], "ticker": sym,
                         "insider": str(r.get("Insider") or "").title(), "title": str(r.get("Position") or ""), "type": kind,
                         "price": price, "qty": _money(r.get("Shares")), "value": _money(r.get("Value"))})
        return pd.DataFrame(rows, columns=["filed", "traded", "ticker", "insider", "title", "type", "price", "qty", "value"])
    return cache.get(("yins", sym), 6 * 3600, load)


@app.get("/api/insiders/{sym}")
@priority(1.3)
def insider_stock(sym: str):
    """Every insider transaction in one stock over the last two years (SEC Form 4, via OpenInsider): open-market buys and
    sales, sales after option exercises, option exercises, grants, gifts, tax withholding. Until 2026-12-01 it showed
    open-market buys and sales for 12 months only (10 TSLA rows; OpenInsider has 86 over 2 years, Yahoo lists 82)."""
    sym = sym.strip().upper()
    try:
        df = openinsider(dict({"s": sym, "fd": "730"}, **ALL_TYPES), ttl=6 * 3600)
        source = "OpenInsider (SEC Form 4 filings; dates are filing dates)"
    except SourceDown:
        df = yahoo_insiders(sym)
        df = df[df["filed"] >= pd.Timestamp.now() - pd.Timedelta(days=730)]
        source = "Yahoo Finance (OpenInsider wasn't responding: buys and sales only; dates are trade dates and can lag the filings)"
    df = df[df["ticker"].str.upper() == sym].sort_values("filed", ascending=False)
    if "flags" in df.columns:
        df = df[~df["flags"].astype(str).str.contains("E", na=False)]
    kinds = [trade_kind(x) for x in df["type"]]
    df = df.assign(side=[k[0] for k in kinds], label=[k[1] for k in kinds])
    off = df["title"].str.contains(OFFICER, na=False).tolist()
    owned = df["Owned"].tolist() if "Owned" in df.columns else [None] * len(df)
    down = df["ΔOwn"].astype(str).tolist() if "ΔOwn" in df.columns else [""] * len(df)

    def summary(d):
        bu, sa = d[d["side"] == "buy"], d[d["side"] == "sale"]
        return {"bought": num(bu["value"].abs().sum()), "sold": num(sa["value"].abs().sum()), "buyers": int(bu["insider"].nunique()),
                "sellers": int(sa["insider"].nunique()), "other": int((d["side"] == "other").sum()), "n": int(len(d))}
    rows = [{"filed": r.filed.isoformat(), "traded": str(r.traded), "insider": r.insider, "title": r.title, "side": r.side,
             "type": r.label, "price": num(r.price), "qty": num(abs(r.qty)), "value": num(abs(r.value)),
             "owned": num(_money(o)) if o is not None else None, "dOwn": "" if dd in ("nan", "None") else dd, "officer": bool(of)}
            for r, of, o, dd in zip(df.itertuples(), off, owned, down)]
    year = df[df["filed"] >= pd.Timestamp.now() - pd.Timedelta(days=365)]
    return {"sym": sym, "year": summary(year), "two_years": summary(df), "rows": rows[:400], "source": source, "note": INSIDER_NOTE}


# ----------------------------------------------------------------------------- up or down? (base rates)
ODDS_FILE = ROOT / "data" / "odds" / "base_rates.json"
ODDS_H = {5: "1 week", 21: "1 month", 63: "3 months"}
EARN_DIR = STORE / "earnings_history"


def base_rates() -> dict | None:
    """data/odds/base_rates.json from scripts/odds_research.py (reloaded when the file changes)."""
    stamp = ODDS_FILE.stat().st_mtime if ODDS_FILE.exists() else 0
    return cache.get(("odds_file", stamp), 24 * 3600,
                     lambda: json.loads(ODDS_FILE.read_text(encoding="utf-8")) if stamp else None)


def long_closes(sym: str) -> pd.Series:
    """Split- and dividend-adjusted daily closes since 2016 (one or two Alpaca requests, cached 6 hours)."""
    def load():
        out, token = [], None
        end = iso(datetime.now(timezone.utc) - timedelta(minutes=16))
        while True:
            p = {"symbols": sym, "timeframe": "1Day", "start": "2016-01-01T00:00:00Z", "end": end, "limit": 10000,
                 "adjustment": "all", "feed": "sip"}
            if token:
                p["page_token"] = token
            js = api.get(f"{DATA}/v2/stocks/bars", p) or {}
            out += (js.get("bars") or {}).get(sym, [])
            token = js.get("next_page_token")
            if not token:
                break
        if not out:
            return pd.Series(dtype=float)
        ix = pd.to_datetime([r["t"] for r in out], utc=True).tz_convert(NY).tz_localize(None).normalize()
        s = pd.Series([float(r["c"]) for r in out], index=ix)
        return s[~s.index.duplicated(keep="last")]
    return cache.get(("long", sym), 6 * 3600, load)


def insider_now(sym: str) -> dict:
    """Officer/director open-market buys of $10K+ filed in the last 30 days."""
    try:
        df = openinsider({"s": sym, "fd": "365", "xp": "1", "xs": "1"}, ttl=6 * 3600)
        src = "OpenInsider"
    except SourceDown:
        try:
            df, src = yahoo_insiders(sym), "Yahoo"
        except Exception:
            return {"known": False}
    df = df[df["ticker"].str.upper() == sym]
    b = df[df["type"].str.startswith("P") & df["title"].str.contains(OFFICER, na=False)
           & (df["value"].abs() >= 10_000) & (df["filed"] >= pd.Timestamp.now() - pd.Timedelta(days=30))]
    if "flags" in b.columns:
        b = b[~b["flags"].str.contains("E", na=False)]
    return {"known": True, "flag": int(len(b) > 0), "value": num(b["value"].abs().sum()), "people": int(b["insider"].nunique()),
            "source": src}


def own_record(c: pd.Series, h: int) -> dict | None:
    """How often this stock was higher h sessions later, every start date since 2017."""
    c = c[c.index >= pd.Timestamp("2017-01-01")]
    r = (c.shift(-h) / c - 1).dropna()
    if len(r) < 250:
        return None
    return {"n": int(len(r)), "up": float((r > 0).mean()), "med": float(r.median()),
            "p10": float(r.quantile(0.1)), "p90": float(r.quantile(0.9)), "since": r.index[0].date().isoformat()}


def _short(s: dict | None) -> dict | None:
    keep = ("n", "stocks", "up", "beat", "mean", "med", "p10", "p90", "ex", "ex_t", "upd_t")
    return {k: s[k] for k in keep if k in s} if s else None


@app.get("/api/odds/{sym}")
@priority(1.1)
def odds(sym: str):
    """Up or down? How often liquid US stocks in the same situation were higher 1 week / 1 month / 3 months later."""
    sym = sym.strip().upper()
    br = base_rates()
    if not br:
        raise HTTPException(503, "The base rates aren't built yet: run scripts\\odds_research.py")
    fund = is_fund(sym)
    ins_job = None if fund else pool.submit(insider_now, sym)
    c = long_closes(sym)
    if c.empty:
        raise HTTPException(404, f"No prices for {sym}")
    today = datetime.now(NY).date()
    ed = None if fund else (earnings_now().get(sym) or cache.get(("ne", sym, today), 6 * 3600, lambda: next_earnings(sym)))
    if not ed and not fund:                              # Yahoo's calendar can be blank while its earnings list has the date
        try:
            reps = cache.get(("ereps", sym), 6 * 3600, lambda: earnings_reports(sym))
            ed = min((r["time"][:10] for r in reps if r["time"][:10] >= today.isoformat()), default=None)
        except Exception:
            ed = None
    k = sum(1 for s, _ in calendar() if today < s <= date.fromisoformat(ed)) if ed else None
    ins = ins_job.result() if ins_job else {"known": False}
    bars = daily_bars([sym]).get(sym)
    dv20 = float((bars["c"] * bars["v"]).tail(20).mean()) if bars is not None and len(bars) else None
    out = {}
    for h, label in ODDS_H.items():
        H = br["h"][str(h)]
        earn = None if ed is None else int(k <= h)
        if ins["known"] and earn is not None:
            cell, used = H.get("cell_ie", {}).get(f"{ins['flag']}|{earn}"), "insider buying and earnings"
        elif ins["known"]:
            cell, used = H["insider"].get(str(ins["flag"])), "insider buying"
        elif earn is not None:
            cell, used = H["earn"].get(str(earn)), "earnings"
        else:
            cell, used = H["all"], "nothing to match on"
        comb = H["combined"]
        lean_dir = None
        if comb.get("pass") and cell and abs(num(cell.get("ex_t")) or 0) >= 2.5 and abs(num(cell.get("upd_t")) or 0) >= 2.5:
            lean_dir = "up" if cell["ex"] > 0 else "down"
        out[str(h)] = {"label": label, "sessions": h, "all": _short(H["all"]), "cell": _short(cell), "used": used,
                       "insider": _short(H["insider"].get(str(ins["flag"]))) if ins["known"] else None,
                       "earn": _short(H["earn"].get(str(earn))) if earn is not None else None, "earn_flag": earn,
                       "own": own_record(c, h), "lean": lean_dir,
                       "combined": {x: comb.get(x) for x in ("pass", "gap", "gap_t", "hit", "baseline", "good_up", "bad_up",
                                                             "good_ex", "bad_ex", "periods")}}
    return clean({"sym": sym, "fund": fund, "dv20": dv20, "liquid": bool(dv20 and dv20 >= 20e6 and float(c.iloc[-1]) > 5),
                  "built": br.get("built"), "insider": ins, "earnings": ed, "earn_sessions": k, "h": out})


def clean(x):
    """NaN and infinity -> None, all the way down (JSON has no NaN)."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    return num(x) if isinstance(x, float) else x


def earnings_reports(sym: str) -> list[dict]:
    """Past and next report times from Yahoo (about 10 s the first time; kept on disk for a week)."""
    f = EARN_DIR / f"{sym}.json"
    try:
        js = json.loads(f.read_text(encoding="utf-8"))
        # a week, but no longer than the next report: Micron's December report was missing for days (2026-12-22)
        due = [t for r in js["rows"] if r.get("eps") is None and (t := pd.Timestamp(r["time"]).timestamp()) < time.time() - 3600 and t > time.time() - 30 * 86400]
        if time.time() - js["saved"] < (4 * 3600 if due else 7 * 86400):
            return js["rows"]
    except Exception:
        pass
    import yfinance as yf
    d = yf.Ticker(sym).get_earnings_dates(limit=48)
    rows = []
    for ts, r in (d.iterrows() if d is not None else []):
        ts = pd.Timestamp(ts)
        ts = ts.tz_convert(NY) if ts.tzinfo else ts.tz_localize(NY)
        rows.append({"time": ts.isoformat(), "est": num(r.get("EPS Estimate")), "eps": num(r.get("Reported EPS")),
                     "surprise": num(r.get("Surprise(%)"))})
    EARN_DIR.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"saved": time.time(), "rows": rows}), encoding="utf-8")
    return rows


@app.get("/api/earnreact/{sym}")
@priority(1.1)
def earnings_reaction(sym: str):
    """Each past report: the week before (5 sessions up to the last close before the news), the reaction (before
    the open -> that day; after the close -> the next day) and the week after (5 sessions from the reaction
    close), each also vs SPY over the same days; then averages by result (beat / missed / in line)."""
    sym = sym.strip().upper()
    if is_fund(sym):
        return {"sym": sym, "fund": True, "rows": []}
    try:
        reps = cache.get(("ereps", sym), 6 * 3600, lambda: earnings_reports(sym))
    except Exception as e:
        raise HTTPException(503, f"Yahoo didn't return earnings dates ({type(e).__name__}); try again in a minute.")
    c = long_closes(sym)
    if c.empty:
        raise HTTPException(404, f"No prices for {sym}")
    ix = c.index
    spy = long_closes("SPY").reindex(ix).ffill()

    def mv(i0, i1, s=c):
        return float(s.iloc[i1] / s.iloc[i0] - 1) if 0 <= i0 < len(ix) and 0 <= i1 < len(ix) else None

    def vs(x, y):
        return None if x is None or y is None else x - y
    periods, listed = revenue_series(sym).get("periods") or [], listed_on(sym)
    seen, rows, nxt = set(), [], None
    for r in sorted(reps, key=lambda x: x["time"]):
        ts = pd.Timestamp(r["time"])
        d = pd.Timestamp(ts.date())
        if d in seen:
            continue
        seen.add(d)
        if d > ix[-1] or (d == ix[-1] and ts.hour >= 16):
            if nxt is None and d.date() >= datetime.now(NY).date():
                nxt = {"time": r["time"], "est": r["est"]}
            continue
        p = int(ix.searchsorted(d))                     # first session on or after the report day
        if p == 0 or p >= len(ix):
            continue
        if ix[p] != d:                                   # weekend or holiday report: the next session reacts
            a, b, timing = p - 1, p, "non-trading day"
        elif ts.hour >= 16:
            a, b, timing = p, p + 1, "after the close"
        elif 0 < ts.hour < 12 or (ts.hour == 0 and ts.minute > 0):
            a, b, timing = p - 1, p, "before the open"
        else:
            a, b, timing = p - 1, p + 1, "time not given (2 days)"
        if b >= len(ix):
            continue
        eps, est, sp = r["eps"], r["est"], r["surprise"]
        # Yahoo's surprise % is worked out before rounding; old split-adjusted EPS rounds to look equal (NVDA 0.01 vs 0.01)
        if sp is not None:
            result = "beat" if sp > 0 else "missed" if sp < 0 else "in line"
        else:
            result = None if eps is None or est is None else "beat" if eps > est else "missed" if eps < est else "in line"
        listing = eps is not None and before_listing(d.date(), periods, listed)
        if listing:
            result = None                                    # a quarter mostly before the listing: not comparable
        if a < 7:
            continue
        pre, post = mv(a - 7, a), (mv(b, b + 7) if b + 7 < len(ix) else None)
        # day by day: the 7 sessions up to the last close before the news, the reaction, the 7 sessions after it
        before = [mv(i - 1, i) for i in range(a - 6, a + 1)]
        after = [mv(i - 1, i) if i < len(ix) else None for i in range(b + 1, b + 8)]
        pts = list(range(a - 7, a + 1)) + [b] + list(range(b + 1, b + 8))     # path from the close 7 days before
        path = [mv(a - 7, i) if i < len(ix) else None for i in pts]
        path_x = [vs(mv(a - 7, i), mv(a - 7, i, spy)) if i < len(ix) else None for i in pts]
        rows.append({"date": d.date().isoformat(), "timing": timing, "est": est, "eps": eps, "result": result,
                     "listing": listing, "surprise": r["surprise"], "move": mv(a, b), "from": ix[a].date().isoformat(), "to": ix[b].date().isoformat(),
                     "pre": pre, "post": post, "pre_x": vs(pre, mv(a - 7, a, spy)),
                     "move_x": vs(mv(a, b), mv(a, b, spy)), "post_x": vs(post, mv(b, b + 7, spy) if b + 7 < len(ix) else None),
                     "before": before, "after": after, "path": path, "path_x": path_x,
                     "start": ix[a - 7].date().isoformat()})
    rows = rows[::-1]
    last = [x["move"] for x in rows[:12]]
    summary = None
    if last:
        summary = {"n": len(last), "up": sum(m > 0 for m in last), "down": sum(m <= 0 for m in last),
                   "avg_abs": float(sum(abs(m) for m in last) / len(last)), "max": max(last), "min": min(last)}

    def avg(xs, k):
        v = [x[k] for x in xs if x[k] is not None]
        return {"avg": float(sum(v) / len(v)), "up": sum(1 for y in v if y > 0), "n": len(v)} if v else None
    by_result = []
    for res in ("beat", "missed", "in line"):
        g = [x for x in rows if x["result"] == res]
        if g:
            mean_path = {k: [(lambda v: sum(v) / len(v) if v else None)([x[k][i] for x in g if x[k][i] is not None])
                             for i in range(16)] for k in ("path", "path_x")}
            by_result.append({"result": res, "n": len(g), "first": g[-1]["date"], **mean_path, **{k: avg(g, k) for k in
                              ("pre", "pre_x", "move", "move_x", "post", "post_x")}})
    tell = None                                          # this stock alone: week before beats vs before misses (vs SPY)
    xb = [x["pre_x"] for x in rows if x["result"] == "beat" and x["pre_x"] is not None]
    xm = [x["pre_x"] for x in rows if x["result"] == "missed" and x["pre_x"] is not None]
    if len(xb) >= 5 and len(xm) >= 5:
        mb, mm = sum(xb) / len(xb), sum(xm) / len(xm)
        vb = sum((v - mb) ** 2 for v in xb) / (len(xb) - 1)
        vm = sum((v - mm) ** 2 for v in xm) / (len(xm) - 1)
        se = math.sqrt(vb / len(xb) + vm / len(xm))
        tell = {"gap": mb - mm, "t": (mb - mm) / se if se else None, "nb": len(xb), "nm": len(xm)}
    # what you can actually see beforehand: did the stock beat the S&P 500 in the 7 days before? then what did the news do?
    runup = []
    for name, cond in (("rose", lambda v: v > 0), ("fell", lambda v: v <= 0)):
        g = [x for x in rows if x["pre_x"] is not None and cond(x["pre_x"])]
        if g:
            mvx = [x["move_x"] for x in g if x["move_x"] is not None]
            runup.append({"group": name, "n": len(g), "beats": sum(1 for x in g if x["result"] == "beat"),
                          "move": sum(x["move"] for x in g) / len(g), "up": sum(1 for x in g if x["move"] > 0),
                          "move_x": sum(mvx) / len(mvx) if mvx else None})
    em = None
    if nxt:
        nd = pd.Timestamp(nxt["time"]).date()
        spot = float(c.iloc[-1])
        sess = {d for d, _ in calendar()}
        fri = nd + timedelta(days=(4 - nd.weekday()) % 7)
        for kk in range(6):                              # the first listed expiry on or after the report (weekly, else monthly)
            exp = fri + timedelta(days=7 * kk)
            while exp not in sess and exp > nd:          # holiday Friday -> Thursday
                exp -= timedelta(days=1)
            if exp < nd or exp not in sess:
                continue
            iv = iv_at(sym, exp, spot)
            if iv:
                m_ = expected_move(iv, sessions_until(exp))
                em = {"em": m_, "expiry": exp.isoformat(), "lo": spot * (1 - m_), "hi": spot * (1 + m_)}
                break
    return clean({"sym": sym, "fund": False, "rows": rows[:16], "reports": len(rows), "summary": summary, "by_result": by_result,
                  "tell": tell, "runup": runup, "next": nxt, "next_em": em, "pooled": earnings_pooled()})


def earnings_pooled() -> dict | None:
    """The all-company result from scripts/earnings_drift.py (data/odds/earnings_drift.json), trimmed for the page."""
    f = ROOT / "data" / "odds" / "earnings_drift.json"
    stamp = f.stat().st_mtime if f.exists() else 0

    def load():
        if not stamp:
            return None
        js = json.loads(f.read_text(encoding="utf-8"))
        br = js.get("by_result", {})
        return {k: js.get(k) for k in ("built", "reports", "companies", "from", "to", "shares", "leak", "rules", "path")} | {
            "beat": br.get("beat"), "miss": br.get("miss")}
    return cache.get(("edrift", stamp), 24 * 3600, load)


# ----------------------------------------------------------------------------- big holders (13F)
NASDAQ_HEAD = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
               "Accept": "application/json, text/plain, */*", "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"}
BIG3 = (("BlackRock", "blackrock"), ("Vanguard", "vanguard"), ("State Street", "state street"))


def _n(x) -> float | None:
    try:
        return float(str(x).replace("$", "").replace(",", "").replace("%", "").strip())
    except ValueError:
        return None


def blackrock_note() -> str:
    """The verdict from scripts/blackrock_13f.py, for the page."""
    f = ROOT / "data" / "odds" / "blackrock_13f.json"
    try:
        js = json.loads(f.read_text(encoding="utf-8"))
        sp = js["spread"]["63"]
        top = js["fifths"]["63"]["fifth 5 (added most)"]
        return (f"Tested on BlackRock's 13F filings {js['from'][:4]}-{js['to'][:4]} ({js['filings']} quarters, scripts\\blackrock_13f.py): "
                f"the stocks it added to most did {top['ex'] * 100:+.2f}% vs the average stock over the next 3 months (t {top['t']:.1f}), "
                f"and {sp['gap'] * 100:+.2f}% vs the ones it cut most (t {sp['t']:.1f}): no signal. "
                f"{len(js.get('passed', []))} of {len(js.get('tests', []))} tests passed.")
    except Exception:
        return "Not tested yet."


def insider_roster(sym: str) -> dict:
    """Insiders' reported holdings (Yahoo's roster from SEC Form 4: shares held directly and indirectly, latest
    transaction) and the share of the company insiders hold (12-hour cache)."""
    def load():
        import yfinance as yf
        tk = yf.Ticker(yahoo_sym(sym))
        rows, pct = [], None
        try:
            df = tk.insider_roster_holders
        except Exception:
            df = None
        if df is not None and len(df):
            for _, x in df.iterrows():
                dr, ir = num(x.get("Shares Owned Directly")), num(x.get("Shares Owned Indirectly"))
                sh = (dr or 0) + (ir or 0)
                if sh <= 0:
                    continue
                when = x.get("Latest Transaction Date")
                rows.append({"name": str(x.get("Name") or "").title(), "role": str(x.get("Position") or ""), "shares": sh,
                             "direct": dr, "indirect": ir, "last": str(x.get("Most Recent Transaction") or ""),
                             "date": pd.Timestamp(when).date().isoformat() if when is not None and pd.notna(when) else None})
        try:
            mh = tk.major_holders
            if mh is not None and "insidersPercentHeld" in mh.index:
                pct = num(mh.loc["insidersPercentHeld"].iloc[0])
        except Exception:
            pass
        return {"rows": rows, "pct": pct}
    try:
        return cache.get(("roster", sym), 12 * 3600, load)
    except Exception:
        return {"rows": [], "pct": None}


def yahoo_holders(sym: str) -> dict:
    """The largest institutions and funds Yahoo lists, in Nasdaq's form."""
    import yfinance as yf
    tk, rows = yf.Ticker(yahoo_sym(sym)), []
    df = tk.institutional_holders
    for _, x in (df.iterrows() if df is not None else []):
        sh, ch = num(x.get("Shares")), num(x.get("pctChange")) or 0.0
        if sh:
            rows.append({"ownerName": str(x.get("Holder") or ""), "date": pd.Timestamp(x.get("Date Reported")).strftime("%m/%d/%Y"), "sharesHeld": sh,
                         "sharesChange": sh - sh / (1 + ch) if ch > -1 else None, "sharesChangePCT": ch * 100})
    pct = None
    try:
        pct = num(tk.major_holders.loc["institutionsPercentHeld"].iloc[0])
    except Exception:
        pass
    return {"all_rows": rows, "ownershipSummary": {"SharesOutstandingPCT": {"value": f"{pct * 100:.2f}%"}} if pct else {}}


@app.get("/api/holders/{sym}")
@priority(1.3)
def holders(sym: str):
    """Big holders (2026-12-01): every institution in the latest quarter's 13F filings (Nasdaq, all pages) and every
    insider with a reported position (officers, directors, 10% owners; Yahoo's Form 4 roster)."""
    sym = sym.strip().upper()

    def load():
        first, rows, off = None, [], 0
        while True:
            r = requests.get(f"https://api.nasdaq.com/api/company/{sym}/institutional-holdings",
                             params={"limit": 1000, "offset": off, "type": "TOTAL", "sortColumn": "marketValue",
                                     "sortOrder": "DESC"}, headers=NASDAQ_HEAD, timeout=(5, 20))
            r.raise_for_status()
            d = (r.json() or {}).get("data") or {}
            first = first if first is not None else d
            ht = d.get("holdingsTransactions") or {}
            page = ((ht.get("table") or {}).get("rows")) or []
            rows += page
            off += 1000
            if not page or off >= (_n(ht.get("totalRecords")) or 0) or off >= 6000:
                break
        return dict(first or {}, all_rows=rows)
    note, top = None, False
    try:
        if time.time() < NASDAQ_REST[0]:
            raise ConnectionError("Nasdaq.com isn't answering")
        d = cache.get(("holders_all", sym), 12 * 3600, load)
        if d.get("all_rows"):
            _disk_save(f"holders_{sym}.json", d)
    except Exception:
        # Nasdaq.com often takes too long (2026-12-22): the copy from last time (these filings are quarterly), or Yahoo's largest ten
        NASDAQ_REST[0] = max(NASDAQ_REST[0], time.time() + 300)
        hit = _disk_load(f"holders_{sym}.json")
        if hit and time.time() - hit[0] < 60 * 86400:
            d, note = hit[1], f"Nasdaq.com isn't answering, so this is the list saved on {datetime.fromtimestamp(hit[0], NY):%b} {datetime.fromtimestamp(hit[0], NY).day}."
        else:
            d = cache.get(("holders_yahoo", sym), 6 * 3600, lambda: yahoo_holders(sym))
            note, top = "Nasdaq.com, which has every holder, isn't answering: these are only the largest, from Yahoo Finance.", True
            if not d.get("all_rows"):
                raise HTTPException(503, "Neither Nasdaq.com nor Yahoo returned holder data; try again later.") from None
    ins = insider_roster(sym)
    summ = d.get("ownershipSummary") or {}
    out_m = _n((summ.get("ShareoutstandingTotal") or {}).get("value"))
    shares_out = num(yinfo(sym).get("sharesOutstanding")) or (out_m * 1e6 if out_m else None)
    rows = []
    for x in d.get("all_rows") or []:
        try:
            when = datetime.strptime(x.get("date", ""), "%m/%d/%Y").date()
        except ValueError:
            continue
        sh = _n(x.get("sharesHeld"))
        rows.append({"name": x.get("ownerName", ""), "date": when.isoformat(), "shares": sh, "chg": _n(x.get("sharesChange")),
                     "chg_pct": (_n(x.get("sharesChangePCT")) or 0) / 100, "pct": sh / shares_out if sh and shares_out else None})
    latest = max((r["date"] for r in rows), default=None)
    current = [r for r in rows if r["date"] == latest and (r["shares"] or 0) > 0]   # older filings: renamed or merged firms
    insiders = [dict(r, pct=r["shares"] / shares_out if shares_out else None) for r in ins["rows"]]
    act = {r.get("positions"): {"holders": _n(r.get("holders")), "shares": _n(r.get("shares"))}
           for part in ("activePositions", "newSoldOutPositions") for r in ((d.get(part) or {}).get("rows") or [])}
    return clean({"sym": sym, "as_of": latest, "note": note, "top": top, "inst_pct": (_n((summ.get("SharesOutstandingPCT") or {}).get("value")) or 0) / 100 or None,
                  "insiders_pct": ins.get("pct"), "shares_out": shares_out, "rows": current, "insiders": insiders, "active": act,
                  "stale": sum(1 for r in rows if r["date"] != latest)})


# ----------------------------------------------------------------------------- buy/sell signals: the two rules that passed testing
# 1. Weak-close bounce on QQQ/SPY (scripts/strategy_search.py, 2026-11-13): buy at the close when the day closes in the
#    bottom 20% of its range; sell at the first later close above the previous day's high. No stop. 2 bps a side.
# 2. Bitcoin 50-day rule in a spot Bitcoin ETF (scripts/btc_etf_timing.py): hold while Bitcoin is above the mean of
#    its last 49 UTC daily closes (= above its 50-day average counting today's price), checked at 3:55 pm ET.
import numpy as np  # noqa: E402

BOUNCE_ETFS = {"QQQ", "SPY", "DIA", "EFA", "EWZ", "XLK", "XLP"}   # passed: QQQ, SPY 2026-11-13; the rest 2026-11-27 (scripts/market_tests.py, on Yahoo and Alpaca data)
BOUNCE_COST = {"EWZ": 0.0003, "XLK": 0.0003, "XLP": 0.0003}       # cost a side; the others 0.0002
BTC_ETFS = {"IBIT", "FBTC", "BITB", "ARKB", "GBTC", "BTCO", "HODL", "EZBC", "BRRR", "BTCW", "BTC"}
BTC_RECORD = ("Tested Mar 2021 - Nov 2026 in a spot Bitcoin ETF at 3:55 pm (scripts\\btc_etf_timing.py): +25.6%/yr with a 50% worst "
              "drop, vs +5.7%/yr for holding. Most of the gain over trading on a crypto app came from the ETF's lower costs, not the timing.")


def ohlc_daily(sym: str, adjustment: str = "all") -> pd.DataFrame:
    """Daily bars since 2016 (SIP, ~16 min delayed), cached 30 minutes. "all": adjusted for splits and dividends, for returns;
    "split": the prices really traded."""
    def load():
        out, token = [], None
        end = iso(datetime.now(timezone.utc) - timedelta(minutes=16))
        while True:
            p = {"symbols": sym, "timeframe": "1Day", "start": "2016-01-01T00:00:00Z", "end": end, "limit": 10000,
                 "adjustment": adjustment, "feed": "sip"}
            if token:
                p["page_token"] = token
            js = api.get(f"{DATA}/v2/stocks/bars", p) or {}
            out += (js.get("bars") or {}).get(sym, [])
            token = js.get("next_page_token")
            if not token:
                break
        if not out:
            return pd.DataFrame(columns=["o", "h", "l", "c"])
        ix = pd.to_datetime([r["t"] for r in out], utc=True).tz_convert(NY).tz_localize(None).normalize()
        df = pd.DataFrame({k: [float(r[k]) for r in out] for k in ("o", "h", "l", "c")}, index=ix)
        return df[~df.index.duplicated(keep="last")]
    return cache.get(("ohlc", sym, adjustment), 1800, load)


def bounce_replay(df: pd.DataFrame, cost: float) -> dict:
    """Replay the weak-close bounce on completed daily bars: trades, statistics and whether it holds now."""
    h, l, c = df["h"].to_numpy(), df["l"].to_numpy(), df["c"].to_numpy()
    rng = h - l
    ibs = np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5)
    pos, trades = None, []
    eq, peak, mdd, eqs = 1.0, 1.0, 0.0, [1.0]
    for i in range(1, len(c)):
        if pos is not None:
            eq *= c[i] / c[i - 1]
            if c[i] > h[i - 1]:
                r = c[i] / pos[1] - 1 - 2 * cost
                eq *= (1 - 2 * cost)
                trades.append({"buy": df.index[pos[0]].date().isoformat(), "buy_px": float(pos[1]),
                               "sell": df.index[i].date().isoformat(), "sell_px": float(c[i]), "ret": float(r), "days": int(i - pos[0])})
                pos = None
        elif ibs[i] < 0.2:
            pos = (i, c[i])
        peak = max(peak, eq)
        mdd = max(mdd, 1 - eq / peak)
        eqs.append(eq)
    yrs = (df.index[-1] - df.index[0]).days / 365.25
    hold = c[-1] / c[0]
    hpk, hmdd = c[0], 0.0
    for v in c:
        hpk = max(hpk, v)
        hmdd = max(hmdd, 1 - v / hpk)
    rets = np.array([t["ret"] for t in trades])
    out = {"from": df.index[0].date().isoformat(), "to": df.index[-1].date().isoformat(), "trades": len(trades),
           "per_year": len(trades) / yrs if yrs else None, "win": float((rets > 0).mean()) if len(rets) else None,
           "avg": float(rets.mean()) if len(rets) else None, "worst": float(rets.min()) if len(rets) else None,
           "cagr": eq ** (1 / yrs) - 1 if yrs else None, "mdd": mdd, "hold_cagr": hold ** (1 / yrs) - 1 if yrs else None,
           "hold_mdd": hmdd, "last": trades[-6:][::-1], "ibs_last": float(ibs[-1]), "last_date": df.index[-1].date().isoformat(),
           "last_close": float(c[-1]), "last_high": float(h[-1])}
    if pos is not None:
        out["open"] = {"buy": df.index[pos[0]].date().isoformat(), "buy_px": float(pos[1]), "now": float(c[-1]),
                       "ret": float(c[-1] / pos[1] - 1)}
    return out


def live_range(sym: str) -> dict | None:
    """Today's price and range so far: the newest trade of any source, IEX's range in real time, widened by the full-market
    (SIP) range up to ~16 minutes ago and by what Yahoo's stream has carried since (2026-12-23)."""
    try:
        js = api.get(f"{DATA}/v2/stocks/snapshots", {"symbols": sym, "feed": "iex"}) or {}
        x = js.get(sym) or {}
        lt, db = x.get("latestTrade") or {}, x.get("dailyBar") or {}
        today = datetime.now(NY).date()
        now_ = lambda y: bool(y.get("t")) and pd.Timestamp(y["t"]).tz_convert(NY).date() == today      # a quiet fund's last IEX trade can be yesterday's
        hi, lo = (float(db["h"]), float(db["l"])) if now_(db) else (-np.inf, np.inf)
        p, when_ = (float(lt["p"]), lt["t"]) if lt.get("p") and now_(lt) else (None, None)
        start = datetime.combine(today, datetime.strptime("09:30", "%H:%M").time(), NY)
        end = datetime.now(timezone.utc) - timedelta(minutes=16)
        if end > start.astimezone(timezone.utc):
            m = api.get(f"{DATA}/v2/stocks/bars", {"symbols": sym, "timeframe": "5Min", "start": iso(start), "end": iso(end),
                                                    "limit": 200, "feed": "sip"}) or {}
            bars = (m.get("bars") or {}).get(sym, [])
            if bars:
                hi, lo = max(hi, max(b["h"] for b in bars)), min(lo, min(b["l"] for b in bars))
        close = datetime.combine(today, datetime.strptime("16:00", "%H:%M").time(), NY)
        q = prices.prices([sym]).get(sym) or {}
        t = pd.Timestamp(q["t"]) if q.get("t") else None
        if t is not None and start <= t <= close and (not when_ or t > pd.Timestamp(when_)):       # only trades of the regular session
            p, when_ = float(q["p"]), q["t"]
        if p is None:
            return None
        heard = prices.recent(sym, max(start, end - timedelta(minutes=2)).timestamp(), close.timestamp())
        hi, lo = max([hi, p, *heard]), min([lo, p, *heard])
        return {"price": p, "high": hi, "low": lo, "pos": (p - lo) / (hi - lo) if hi > lo else 0.5, "time": when_}
    except Exception:
        return None


def bounce_on(sig: pd.DataFrame, other: pd.Series, cost: float) -> dict:
    """The bounce rule's signals from one fund (QQQ) traded in another (QLD, 2x), on the other fund's closes."""
    other = other.reindex(sig.index).ffill()
    h, l, c, o = sig["h"].to_numpy(), sig["l"].to_numpy(), sig["c"].to_numpy(), other.to_numpy()
    rng = h - l
    ibs = np.where(rng > 0, (c - l) / np.where(rng > 0, rng, 1), 0.5)
    start = int(np.argmax(~np.isnan(o)))
    pos, trades = None, []
    eq, peak, mdd = 1.0, 1.0, 0.0
    for i in range(start + 1, len(c)):
        if pos is not None:
            eq *= o[i] / o[i - 1]
            if c[i] > h[i - 1]:
                eq *= 1 - 2 * cost
                trades.append({"buy": sig.index[pos[0]].date().isoformat(), "buy_px": float(pos[1]),
                               "sell": sig.index[i].date().isoformat(), "sell_px": float(o[i]), "ret": float(o[i] / pos[1] - 1 - 2 * cost)})
                pos = None
        elif ibs[i] < 0.2:
            pos = (i, o[i])
        peak = max(peak, eq)
        mdd = max(mdd, 1 - eq / peak)
    yrs = (sig.index[-1] - sig.index[start]).days / 365.25
    hold = o[-1] / o[start]
    hpk, hmdd = o[start], 0.0
    for v in o[start:]:
        hpk = max(hpk, v)
        hmdd = max(hmdd, 1 - v / hpk)
    rets = np.array([t["ret"] for t in trades])
    out = {"from": sig.index[start].date().isoformat(), "trades": len(trades), "win": float((rets > 0).mean()) if len(rets) else None,
           "avg": float(rets.mean()) if len(rets) else None, "worst": float(rets.min()) if len(rets) else None,
           "cagr": eq ** (1 / yrs) - 1 if yrs else None, "mdd": mdd, "hold_cagr": hold ** (1 / yrs) - 1 if yrs else None,
           "hold_mdd": hmdd, "last": trades[-6:][::-1], "last_close": float(o[-1])}
    if pos is not None:
        out["open"] = {"buy": sig.index[pos[0]].date().isoformat(), "buy_px": float(pos[1]), "now": float(o[-1])}
    return out


def completed(df: pd.DataFrame) -> pd.DataFrame:
    """Only finished sessions: today's bar once it is final (the full-market feed runs ~16 minutes behind the 4 pm close),
    and never a bar dated later (2026-12-03: from 2026-12-06 the overnight session belongs to the next trading day and
    could start that day's bar at 9 pm)."""
    now = datetime.now(NY)
    last = now.date() if now.time() >= datetime.strptime("16:20", "%H:%M").time() else now.date() - timedelta(days=1)
    return df[[d.date() <= last for d in df.index]] if len(df) else df


def bounce_signal(sym: str, cost: float = 0.0002) -> dict:
    df = ohlc_daily(sym)
    if len(df) < 300:
        raise HTTPException(404, f"Not enough daily prices for {sym}")
    rep = bounce_replay(completed(df), cost)
    is_open = bool(clock().get("is_open"))
    out = {"sym": sym, "rule": "bounce", "replay": rep, "market_open": is_open, "live": None,
           "state": "holding" if "open" in rep else "flat"}
    if is_open:
        live = live_range(sym)
        out["live"] = live
        if live:
            if "open" in rep:
                out["action"] = "sell" if live["price"] > rep["last_high"] else "hold"
            else:
                out["action"] = "buy" if live["pos"] < 0.2 else "wait"
    return out


def btc_signal() -> dict:
    def load():
        start = iso(datetime.now(timezone.utc) - timedelta(days=430))
        js = api.get(f"{DATA}/v1beta3/crypto/us/bars", {"symbols": "BTC/USD", "timeframe": "1Day", "start": start, "limit": 1000}) or {}
        bars = (js.get("bars") or {}).get("BTC/USD", [])
        lt = api.get(f"{DATA}/v1beta3/crypto/us/latest/trades", {"symbols": "BTC/USD"}) or {}
        return bars, ((lt.get("trades") or {}).get("BTC/USD") or {})
    bars, last = cache.get(("btc",), 120, load)
    today_utc = datetime.now(timezone.utc).date().isoformat()
    closes = [(b["t"][:10], float(b["c"])) for b in bars if b["t"][:10] < today_utc]                   # completed UTC days
    if len(closes) < 60 or not last.get("p"):
        raise HTTPException(503, "Not enough Bitcoin prices from Alpaca right now.")
    price = float(last["p"])
    level = sum(c for _, c in closes[-49:]) / 49
    # the daily-close version of the rule over the last year: each switch in or out
    switches, state = [], None
    for k in range(49, len(closes)):
        d, c = closes[k]
        inn = c > sum(x for _, x in closes[k - 49:k]) / 49
        if state is not None and inn != state:
            switches.append({"date": d, "to": "IN" if inn else "OUT", "price": c})
        state = inn
    return {"rule": "btc50", "price": price, "level": level, "in": price > level, "gap": price / level - 1,
            "time": last.get("t"), "switches": switches[-6:][::-1], "record": BTC_RECORD,
            "last_close": {"date": closes[-1][0], "close": closes[-1][1]}}


@app.get("/api/signals")
def signals():
    """The two tested rules, live: QQQ (and SPY) weak-close bounce and the Bitcoin 50-day rule."""
    out = {}
    for s in ("QQQ", "SPY"):
        try:
            out[s] = bounce_signal(s)
        except Exception as e:
            out[s] = {"error": str(e)}
    try:                                                     # the same QQQ signals traded in QLD (2x QQQ)
        lev = bounce_on(completed(ohlc_daily("QQQ")), completed(ohlc_daily("QLD"))["c"], 0.0002)
        live = live_range("QLD") if out.get("QQQ", {}).get("market_open") else None
        out["QQQ"]["lever"] = {"sym": "QLD", **lev, "live": live}
    except Exception as e:
        if "QQQ" in out and isinstance(out["QQQ"], dict):
            out["QQQ"]["lever"] = {"error": str(e)}
    try:
        out["BTC"] = btc_signal()
    except Exception as e:
        out["BTC"] = {"error": str(getattr(e, "detail", e))}
    return clean(out)


@app.get("/api/signal/{sym}")
@priority(1.0)
def signal_for(sym: str):
    """Buy/sell signal for one symbol: a tested rule if one applies, otherwise how the QQQ rule would have done on it."""
    sym = sym.strip().upper()
    if sym in BOUNCE_ETFS:
        return clean({"kind": "tested", **bounce_signal(sym, BOUNCE_COST.get(sym, 0.0002))})
    if sym in BTC_ETFS:
        return clean({"kind": "btc", "sym": sym, **btc_signal()})
    df = ohlc_daily(sym)
    if len(df) < 300:
        return clean({"kind": "none", "sym": sym, "note": "Less than about a year of prices, so there's nothing to test on."})
    return {"kind": "none", "sym": sym}                   # the page shows no card for these (2026-12-01)


# ----------------------------------------------------------------------------- what each company does (2026-11-27)
# A short summary of what each company does: Yahoo's business description,
# cut to a sentence or two (dashboard/company.py), saved in data/news/profiles.json and refreshed every 30 days.
PROFILE_FILE = STORE / "profiles.json"
_prof = {"d": None, "lock": threading.Lock(), "dirty": False}


def _profiles() -> dict:
    with _prof["lock"]:
        if _prof["d"] is None:
            try:
                _prof["d"] = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
            except Exception:
                _prof["d"] = {}
        return _prof["d"]


def _save_profiles() -> None:
    with _prof["lock"]:
        if not _prof["dirty"]:
            return
        STORE.mkdir(parents=True, exist_ok=True)
        tmp = PROFILE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_prof["d"]), encoding="utf-8")
        tmp.replace(PROFILE_FILE)
        _prof["dirty"] = False


def yahoo_sym(sym: str) -> str:
    if sym in COINS:
        return COINS[sym]["yahoo"]
    return sym if sym.endswith((".TO", ".V", ".CN", ".NE")) else sym.replace(".", "-")


def _profile_age_ok(p: dict | None) -> bool:
    if not p:
        return False
    try:
        age = (datetime.now().date() - date.fromisoformat(p.get("fetched", "2000-01-01"))).days
    except ValueError:
        return False
    return age < (3 if p.get("missing") else 30)


def profile(sym: str, fetch: bool = True, save: bool = True) -> dict | None:
    """What the company or fund does. `sym` is a US symbol (NVDA) or a Yahoo symbol for a Canadian listing (ATD.TO)."""
    d = _profiles()
    p = d.get(sym)
    if _profile_age_ok(p) or not fetch:
        return None if (not p or p.get("missing")) else p
    try:
        import yfinance as yf
        info = yf.Ticker(yahoo_sym(sym)).info or {}
    except Exception:                                         # Yahoo busy or down: keep what we had
        return None if (not p or p.get("missing")) else p
    if not (info.get("longBusinessSummary") or str(info.get("quoteType", "")).upper() in ("ETF", "MUTUALFUND")):
        new = {"sym": sym, "missing": True, "fetched": datetime.now().date().isoformat()}
    else:
        new = make_profile(sym, yahoo_sym(sym), "", info)
        if not new.get("name") or new["name"] == sym:
            new["name"] = name_of(sym) or sym
    with _prof["lock"]:
        d[sym] = new
        _prof["dirty"] = True
    if save:
        _save_profiles()
    return None if new.get("missing") else new


def with_about(rows: list[dict]) -> None:
    d = _profiles()
    for m in rows:
        pr = d.get((m or {}).get("sym"))
        if pr and not pr.get("missing"):
            m["about"] = pr.get("about")
            m["ind"] = pr.get("industry") or (pr.get("category") if pr.get("kind") == "fund" else None)


def warm_profiles(syms, limit: int = 25) -> int:
    d, n = _profiles(), 0
    for s in syms:
        if _profile_age_ok(d.get(s)):
            continue
        profile(s, save=False)
        n += 1
        if n >= limit:
            break
        time.sleep(0.3)
    _save_profiles()
    return n


@app.get("/api/profile/{sym}")
def get_profile(sym: str):
    sym = sym.strip().upper()
    pr = profile(sym)
    if not pr:
        raise HTTPException(404, f"No company description for {sym}")
    return pr


# ----------------------------------------------------------------------------- Wall Street analysts (2026-11-27)
# What Wall Street analysts and the company itself expect:
# Yahoo's consensus and each firm's calls, how past targets on the stock turned out, and the
# company's own forecasts from headlines. Shown as information; not tested as a buy/sell signal.
def split_daily(sym: str) -> pd.DataFrame:
    """Daily high/low/close since 2016 adjusted for splits only, to compare with analysts' dollar targets."""
    def load():
        out, token = [], None
        end = iso(datetime.now(timezone.utc) - timedelta(minutes=16))
        while True:
            q = {"symbols": sym, "timeframe": "1Day", "start": "2016-01-01T00:00:00Z", "end": end, "limit": 10000,
                 "adjustment": "split", "feed": "sip"}
            if token:
                q["page_token"] = token
            js = api.get(f"{DATA}/v2/stocks/bars", q) or {}
            out += (js.get("bars") or {}).get(sym, [])
            token = js.get("next_page_token")
            if not token:
                break
        if not out:
            return pd.DataFrame(columns=["h", "l", "c"])
        ix = pd.to_datetime([r["t"] for r in out], utc=True).tz_convert(NY).tz_localize(None).normalize()
        df = pd.DataFrame({k: [float(r[k]) for r in out] for k in ("h", "l", "c")}, index=ix)
        return df[~df.index.duplicated(keep="last")]
    return cache.get(("split", sym), 6 * 3600, load)


def symbol_news(sym: str, cap: int = 300) -> list[dict]:
    """Every headline Alpaca's archive has for one symbol (newest first, up to `cap`)."""
    def load():
        out, token = [], None
        while len(out) < cap:
            q = {"symbols": sym, "start": iso(news_start()), "limit": 50, "sort": "desc"}
            if token:
                q["page_token"] = token
            js = api.get(f"{DATA}/v1beta1/news", q) or {}
            out += js.get("news", [])
            token = js.get("next_page_token")
            if not token:
                break
        return out
    return cache.get(("symnews", sym, cap), 6 * 3600, load)


def company_news(sym: str) -> list[dict]:
    """The latest 100 headlines plus those from the days around each earnings report in Alpaca's archive (a heavily
    covered stock like TSLA has so many headlines that the newest few hundred reach back only a few weeks)."""
    def load():
        seen, out = set(), []

        def add(rows):
            for n in rows:
                if n.get("id") not in seen:
                    seen.add(n.get("id"))
                    out.append(n)
        add(symbol_news(sym, 50))
        try:
            reps = earnings_reports(sym)
        except Exception:
            reps = []
        t0, now = news_start(), datetime.now(timezone.utc)
        for r in reps:
            try:
                t = datetime.fromisoformat(r["time"]).astimezone(timezone.utc)
            except Exception:
                continue
            if not t0 <= t <= now:
                continue
            token, got = None, 0
            while got < 50:                                   # the release and the first days of coverage
                q = {"symbols": sym, "start": iso(t - timedelta(hours=3)), "end": iso(min(now, t + timedelta(days=3))),
                     "limit": 50, "sort": "asc"}
                if token:
                    q["page_token"] = token
                js = api.get(f"{DATA}/v1beta1/news", q) or {}
                rows = js.get("news", [])
                add(rows)
                got += len(rows)
                token = js.get("next_page_token")
                if not token:
                    break
        return out
    return cache.get(("conews", sym), 6 * 3600, load)


# Each firm's newest calls come from headlines (2026-12-22): Yahoo's list of them stopped on 2026-11-12 for every stock,
# while its averages, counts and estimates still move. Headlines have about a quarter of all calls and half of the
# upgrades and downgrades. Checked against Yahoo's list for October and November: 131 of 133 targets the same.
_calls: dict = {}
CALLS_V = 1                                                   # one higher whenever calls.py reads differently: starts the saved lists anew


def headline_calls(sym: str, since: str) -> list[dict]:
    """Calls on `sym` in headlines since a date, looked up again every 10 minutes (only the new headlines)."""
    def load():
        old = _calls.get(sym) or (_disk_load(f"calls{CALLS_V}_{sym}.json") or (0, None))[1] or {"until": None, "calls": []}
        until = datetime.fromisoformat(old["until"]) if old["until"] else None
        t0 = datetime.fromisoformat(since).replace(tzinfo=timezone.utc) - timedelta(days=4)
        t0 = max(t0, datetime.now(timezone.utc) - timedelta(days=120)) if until is None else until - timedelta(hours=2)
        now, token, got = datetime.now(timezone.utc), None, []
        for _ in range(20):
            q = {"symbols": sym, "start": iso(t0), "end": iso(now), "limit": 50, "sort": "desc", "include_content": "true"}
            if token:
                q["page_token"] = token
            js = api.get(f"{DATA}/v1beta1/news", q)
            if js is None:                                    # no answer: keep what we have and try again next time
                return old["calls"]
            got += js.get("news", [])
            token = js.get("next_page_token")
            if not token:
                break
        more = []                                             # Yahoo's and Nasdaq's headlines, if they name this stock alone
        for fetch in (yahoo_cached, nasdaq_cached):
            try:
                more += [n for n in fetch(sym) if classify(n)["symbols"] == [sym] and names_index().names_it(n.get("headline") or "", sym)]
            except Exception:
                pass
        seen, calls = {c["url"] for c in old["calls"]}, list(old["calls"])
        for n in [n for n in got if sym in classify(n)["symbols"]] + more:
            if n.get("url") in seen or n["created_at"] < iso(t0) and until is None:
                continue
            t = datetime.fromisoformat(n["created_at"].replace("Z", "+00:00")).astimezone(NY)
            calls += [{**c, "date": t.date().isoformat(), "headline": n.get("headline")} for c in read_calls(n, sym)]
        _calls[sym] = {"until": now.isoformat(), "calls": calls}
        _disk_save(f"calls{CALLS_V}_{sym}.json", _calls[sym])
        return calls
    return cache.get(("calls", sym), 600, load)


@app.get("/api/analysts/{sym}")
@priority(1.0)
def analysts(sym: str):
    d = analysts_base(sym)
    if d.get("fund"):
        return d
    old = d.get("calls") or []
    last = old[0]["date"] if old else None
    try:
        news = headline_calls(d["sym"], last or (datetime.now(NY).date() - timedelta(days=60)).isoformat())
    except Exception:
        news = []
    scale = lambda rows: [in_todays_shares(c, d.get("splits") or []) for c in rows]
    calls = merge_calls(scale(old), scale(news))
    if d.get("currency") == "USD":                            # the price now, not the one from when Yahoo was last asked
        d = {**d, "price": (prices.prices([d["sym"]]).get(d["sym"]) or {}).get("p") or d.get("price")}
    return clean({**d, "calls": calls[:25], "firms_now": firms_now(scale(d.get("firms_now") or []), calls), "yahoo_last": last})


def analysts_base(sym: str) -> dict:
    """Yahoo's analyst data, the record of past targets and the company's own forecasts."""
    sym = sym.strip().upper()
    if sym not in assets():
        raise HTTPException(404, f"Unknown symbol {sym}")

    def load():
        pr = profile(sym)
        if is_fund(sym) or (pr and pr.get("kind") == "fund"):
            return {"sym": sym, "fund": True, "underlying": (pr or {}).get("underlying")}
        px_job, news_job = io_pool.submit(split_daily, sym), io_pool.submit(company_news, sym)  # in parallel with Yahoo
        data, ud = yahoo_analysts(yahoo_sym(sym))
        splits = data.pop("_splits", None)
        data["splits"] = [[pd.Timestamp(t).date().isoformat(), float(r)] for t, r in splits.items()] if splits is not None else []
        try:
            rec = target_record(ud, px_job.result(), splits)
        except Exception as exc:
            rec = {"n": 0, "error": f"{type(exc).__name__}: {exc}"[:160]}
        try:
            firms = {c.get("firm") for c in data.get("calls", [])} | {f.get("firm") for f in data.get("firms_now", [])}
            fc = company_forecasts(news_job.result(), firms=firms, self_sym=sym,
                                   company=(pr or {}).get("name") or name_of(sym))
        except Exception:
            fc = []
        return clean({"sym": sym, "fund": False, **data, "record": rec, "forecasts": fc,
                      "news_from": news_start().date().isoformat(), "updated": datetime.now(NY).isoformat()})
    return cache.get(("analysts", sym), 2 * 3600, load)


# ----------------------------------------------------------------------------- live news (2026-11-27)
def _movers() -> set:
    hit = cache.d.get(("overview", 1))
    ov = hit[1] if hit else {}
    return {m["sym"] for part in ("gainers", "losers") for m in ov.get(part, []) if m.get("sym")}


live = LiveNews(STORE, _keys(), lambda u, q=None: api.get(u, q, bg=True), assets, load_watch, _movers,
                lambda: time.time() - LAST_USE[0] < 600, classify)
live.start()


@app.get("/api/live")
def live_feed(scope: str = "top", after: int = 0, cv: int = -1):
    """Headlines newer than `after` for one filter (top / us / ca / crypto / watch / all), with today's change per ticker
    (a coin's over 24 hours)."""
    v = live.view(scope if scope in ("top", "us", "ca", "crypto", "watch", "all") else "top", max(0, after))
    keys = set(v.pop("keys"))
    if after == 0 or cv != v["cv"]:
        v["chg"] = live.q.values(keys)
    d = _profiles()
    want = keys if after == 0 else {c["q"] for it in v["items"] for c in it["chips"]}
    v["about"] = {k: {"name": pr.get("name"), "about": pr.get("about"),
                      "ind": pr.get("industry") or (pr.get("category") if pr.get("kind") == "fund" else None)}
                  for k in want if (pr := d.get(k)) and not pr.get("missing") and pr.get("about")}
    return v


# ----------------------------------------------------------------------------- live prices (2026-12-01)
prices = LivePrices(_keys(), api.get, lambda: time.time() - LAST_USE[0] < 600)   # snapshots: on behalf of a page
prices.start()


def trading_day(now_ny: datetime, days: set) -> date:
    """The trading day a trade now belongs to. It rolls over at 9 pm on a night before a trading day (2026-12-03; until
    then it rolled over at 4 am): the overnight session belongs to the next day, so its prices compare with today's
    4 pm close."""
    nxt = now_ny.date() + timedelta(days=1)
    return nxt if now_ny.hour >= 21 and nxt in days else now_ny.date()


def prev_close_map(syms: list[str]) -> dict:
    """Official close of the session before the current one, from the full-market daily bars already in memory
    (missing symbols are fetched in the background, so a live quote never waits for them)."""
    days = [d for d, _ in calendar()]
    sess = [d for d in days if d <= trading_day(datetime.now(NY), set(days))]
    if not sess:
        return {}
    cur = sess[-1]
    i = sess.index(cur)
    prev = sess[i - 1] if i > 0 else cur
    out, missing = {}, []
    with _bars_lock:
        for s in syms:
            hit = _bars.get(s)
            if hit is None or not len(hit[1]):
                missing.append(s)
                continue
            c = hit[1]["c"]
            c = c[[d <= prev for d in c.index]]
            if len(c):
                out[s] = float(c.iloc[-1])
    if missing:
        pool.submit(in_bg, daily_bars, missing)
    return out


def session_at(now_ny: datetime, days: set, is_open: bool) -> str:
    """open, pre (4-9:30 am), post (4-8 pm), pause (8-9 pm) or overnight (9 pm-4 am) on a night before a trading day, or
    closed. From 2026-12-06 the exchanges trade 23 hours a day, Sunday 9 pm to Friday 8 pm ET, and the overnight session
    belongs to the next trading day; before that only ATSs such as Blue Ocean traded overnight."""
    if is_open:
        return "open"
    today, mins = now_ny.date(), now_ny.hour * 60 + now_ny.minute
    if today in days and 240 <= mins < 570:
        return "pre"
    if today in days and 960 <= mins < 1200:
        return "post"
    if mins >= 1200 and today + timedelta(days=1) in days:
        return "pause" if mins < 1260 else "overnight"
    if mins < 240 and today in days:
        return "overnight"
    return "closed"


def session_now() -> str:
    return session_at(datetime.now(NY), {d for d, _ in calendar()}, bool(clock().get("is_open")))


# ----------------------------------------------------------------------------- crypto (2026-12-03)
# Bitcoin, Ether and Solana for watching (dashboard/crypto.py): live prices, intraday bars and the order book from
# Alpaca's crypto data (free, real time, around the clock), daily history from Yahoo Finance (the whole market: Alpaca's
# own daily highs and lows can be far off), headlines from Yahoo. No buy/sell signal.
# window -> bars for the change, range and mini chart, keeping every Nth. Alpaca pages its hourly crypto bars about a week
# at a time (92 days of them took 39 requests, 2026-12-03), so windows of 30 days and more use the daily history.
CRYPTO_SRC = {1: ("5m", 3), 7: ("1h", 1), 30: ("1d", 1), 90: ("1d", 1), 365: ("1d", 1)}
CRYPTO_INTRA = {"1D": ("5Min", 1), "5D": ("30Min", 5), "1M": ("1Hour", 31)}   # chart range -> Alpaca's bars, days back
CRYPTO_LONG = {"6M": 183, "1Y": 366, "5Y": 5 * 366}                             # chart range -> days of daily history


def crypto_last() -> dict:
    return cache.get(("c_last",), 2, lambda: crypto.latest(api.get, list(COINS)))


def _crypto_yahoo() -> dict:
    try:
        rows, vol = crypto.yahoo_daily(list(COINS))
    except Exception:
        rows, vol = {}, {}
    return {"rows": rows, "vol": vol, "at": time.time()}


def crypto_yahoo() -> dict:
    """Yahoo Finance's daily bars per coin (from 2014) and its 24-hour dollar volume, read every half hour. If a coin is
    missing, Yahoo is asked again after two minutes; until then that coin falls back on Alpaca's daily bars."""
    y = cache.get(("c_yahoo",), 1800, _crypto_yahoo)
    if len(y["rows"]) < len(COINS) and time.time() - y["at"] > 120:
        y = cache.get(("c_yahoo",), 120, _crypto_yahoo)
    return y


def clipped(bars: dict) -> dict:
    """Alpaca's intraday bars with each finished day's wicks held to that day's market-wide range (Yahoo's daily bars)."""
    y = crypto_yahoo()
    return {k: crypto.no_spikes(crypto.clip(rows, crypto.day_ranges((y["rows"].get(k) or [])[-45:], y["at"]))) for k, rows in bars.items()}


def crypto_5min() -> dict:
    """The last 26 hours of 5-minute bars per coin: the 24-hour change and range, the 1-day mini chart."""
    return cache.get(("c_5m",), 60, lambda: clipped(crypto.bars(api.get, list(COINS), "5Min", datetime.now(timezone.utc) - timedelta(hours=26))))


def crypto_hourly() -> dict:
    """The last 8 days of hourly bars per coin: the 7-day window."""
    return cache.get(("c_1h",), 300, lambda: clipped(crypto.bars(api.get, list(COINS), "1Hour", datetime.now(timezone.utc) - timedelta(days=8))))


def crypto_daily() -> dict:
    """Daily bars per coin: Yahoo's history, or Alpaca's (from 2021) for a coin Yahoo didn't return, with today (and any
    day Yahoo hadn't finished when it was read) brought up to date from Alpaca's 5-minute bars. So the 24-hour range
    always sits inside the 30-day, 52-week and all-time figures."""
    y = crypto_yahoo()
    rows = y["rows"]
    if not all(rows.get(k) for k in COINS):
        alp = cache.get(("c_1d",), 3600, lambda: crypto.bars(api.get, list(COINS), "1Day", datetime(2021, 1, 1, tzinfo=timezone.utc)))
        rows = {k: rows.get(k) or alp.get(k) or [] for k in COINS}
    m5 = crypto_5min()
    return {k: crypto.catch_up(v, m5.get(k) or [], y["at"]) for k, v in rows.items()}


def hist_src(key: str) -> str:
    """Where a coin's daily history comes from right now: "yahoo", or "alpaca" when Yahoo didn't return it."""
    return "yahoo" if crypto_yahoo()["rows"].get(key) else "alpaca"


def coin_key(key: str) -> str:
    k = key.strip().upper()
    k = BY_SHORT.get(k, k)
    if k not in COINS:
        raise HTTPException(404, f"Unknown coin {key}")
    return k


def coin_row(key: str, days: int) -> dict:
    """A coin's price, its change over 24 hours and over the window, the window's range and mini chart, and its latest
    headline. Crypto windows are calendar days: it trades around the clock."""
    c, now = COINS[key], time.time()
    p, t = crypto_last().get(key, (None, None))
    src, step = CRYPTO_SRC.get(days, ("1h", 1))
    rows = {"5m": crypto_5min, "1h": crypto_hourly, "1d": crypto_daily}[src]().get(key) or []
    ref = crypto.price_at(rows, now - days * 86400)
    ref24 = crypto.price_at(crypto_5min().get(key) or [], now - 86400)
    win = [r for r in rows if crypto.ts(r["t"]) >= now - days * 86400]
    extra = [p] if p else []
    news = [n for n in yahoo_cached(key) if key in (n.get("symbols") or [])]
    top = max(news, key=lambda n: n.get("created_at") or "", default=None)
    return {"sym": key, "short": c["short"], "name": c["name"], "price": p, "t": t, "crypto": True,
            "chg": (p / ref - 1) if p and ref else None, "chg24h": (p / ref24 - 1) if p and ref24 else None,
            "hi": max([float(r["h"]) for r in win] + extra, default=None), "lo": min([float(r["l"]) for r in win] + extra, default=None),
            "spark": [float(r["c"]) for r in win][::step] + extra,
            "latest": {"headline": top["headline"], "url": top["url"], "time": top["created_at"]} if top else None,
            "score": None, "why": [], "fund": False}


def crypto_quotes(keys: list[str]) -> dict:
    """Live coin prices for /api/quotes: the latest price (the bid/ask midpoint) against the price 24 hours earlier."""
    if not keys:
        return {}
    last, hist, now, out = crypto_last(), crypto_5min(), time.time(), {}
    for k in keys:
        if k in last:
            p, t = last[k]
            ref = crypto.price_at(hist.get(k) or [], now - 86400)
            out[k] = {"p": p, "t": t, "src": "crypto", "prev": ref, "ext": False, "chg": (p / ref - 1) if ref else None,
                      "p24": ref}
    return out


def coin_news(keys: list[str], days: int) -> list[dict]:
    """The coins' Yahoo headlines over the window, tagged and toned like the stock headlines."""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    known, out = assets(), []
    for n in merge_news(*[yahoo_cached(k) for k in keys]):
        if (n.get("created_at") or "") < since or not any(k in (n.get("symbols") or []) for k in keys):
            continue
        c = classify(n)
        c["symbols"] = [s for s in c.get("symbols") or [] if s in COINS or s in known]
        c["source"], c["via"], c["video"] = n.get("source"), "Yahoo", bool(n.get("video"))
        out.append(c)
    return out


@app.get("/crypto/{short}")
def crypto_page(short: str):
    return FileResponse(STATIC / "crypto.html")


@app.get("/api/crypto/overview")
@crit
def crypto_overview(days: int = 7):
    """The main page's crypto mode: each coin's price, 24-hour and window change, range and mini chart, and the coins'
    headlines over the window."""
    if days not in SESSIONS:
        days = 7
    watched = set(load_watch())
    feed = coin_news(list(COINS), days)
    return {"days": days, "updated": datetime.now(NY).isoformat(),
            "coins": [dict(coin_row(k, days), watched=k in watched) for k in COINS],
            "feed": feed[:300], "oldest": min((n["time"] for n in feed if n.get("time")), default=None)}


@app.get("/api/crypto/coin/{key}")
@crit
def crypto_coin(key: str, days: int = 7):
    """A coin page's main numbers: price, 24-hour and window change, the 24-hour and 52-week ranges, the highest price
    in the daily history (`hist`: "yahoo" from 2014, or "alpaca" from 2021 when Yahoo didn't answer), the 24-hour volume
    on Alpaca's venue (vol24 in coins, dvol24 in dollars) and the whole market's in dollars (mvol24, from Yahoo)."""
    key = coin_key(key)
    if days not in SESSIONS:
        days = 7
    row, now = coin_row(key, days), time.time()
    day = [r for r in crypto_5min().get(key) or [] if crypto.ts(r["t"]) >= now - 86400]
    daily = crypto_daily().get(key) or []
    yr = [r for r in daily if crypto.ts(r["t"]) >= now - 365 * 86400]
    p = row["price"]
    extra = [p] if p else []
    hi52 = max(yr, key=lambda r: float(r["h"]), default=None)
    lo52 = min(yr, key=lambda r: float(r["l"]), default=None)
    ath = max(daily, key=lambda r: float(r["h"]), default=None)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    hi52v, hi52d = (float(hi52["h"]), hi52["t"][:10]) if hi52 else (None, None)
    lo52v, lo52d = (float(lo52["l"]), lo52["t"][:10]) if lo52 else (None, None)
    athv, athd = (float(ath["h"]), ath["t"][:10]) if ath else (None, None)
    if p and hi52v and p > hi52v:                            # the live price is past the history's last reading
        hi52v, hi52d = p, today
    if p and lo52v and p < lo52v:
        lo52v, lo52d = p, today
    if p and athv and p > athv:
        athv, athd = p, today
    return clean(dict(row, days=days, watched=key in load_watch(), hist=hist_src(key),
                      hi24=max([float(r["h"]) for r in day] + extra, default=None), lo24=min([float(r["l"]) for r in day] + extra, default=None),
                      vol24=sum(float(r["v"]) for r in day), dvol24=sum(float(r["v"]) * float(r.get("vw") or r["c"]) for r in day),
                      mvol24=crypto_yahoo()["vol"].get(key),
                      hi52=hi52v, hi52_date=hi52d, lo52=lo52v, lo52_date=lo52d, ath=athv, ath_date=athd,
                      data_from=daily[0]["t"][:10] if daily else None))


@app.get("/api/crypto/bars/{key}")
@crit
def crypto_bars(key: str, range: str = "1Y"):
    """Chart bars: Alpaca's 5-minute bars for 1 day, 30-minute for 5 days and hourly for a month (wicks held to each
    finished day's market-wide range; times read as New York time), then the daily history for 6 months and a year, by
    the week for 5 years (UTC days). Volume is in dollars: Alpaca's venue for its bars (src "alpaca"), the whole market
    for Yahoo's (src "yahoo")."""
    key = coin_key(key)
    intraday = range in CRYPTO_INTRA
    if intraday:
        tf, span = CRYPTO_INTRA[range]
        rows = cache.get(("c_bars", key, range), 30 if range in ("1D", "5D") else 300,
                         lambda: clipped(crypto.bars(api.get, [key], tf, datetime.now(timezone.utc) - timedelta(days=span))).get(key) or [])
        src = "alpaca"
    else:
        since = (datetime.now(timezone.utc) - timedelta(days=CRYPTO_LONG.get(range, CRYPTO_LONG["1Y"]))).strftime("%Y-%m-%d")
        rows, src = crypto_daily().get(key) or [], hist_src(key)
        rows = [r for r in (crypto.weekly(rows) if range == "5Y" else rows) if r["t"][:10] >= since]
    out = []
    for r in rows:
        t_ = pd.Timestamp(r["t"])
        tv = int((t_.tz_convert(NY).tz_localize(None) - pd.Timestamp("1970-01-01")).total_seconds()) if intraday else t_.strftime("%Y-%m-%d")
        vol = float(r["v"]) if src == "yahoo" else float(r["v"]) * float(r.get("vw") or r["c"])
        out.append({"time": tv, "open": r["o"], "high": r["h"], "low": r["l"], "close": r["c"], "volume": vol})
    return {"bars": out, "src": src}


@app.get("/api/crypto/book/{key}")
@crit
def crypto_book(key: str):
    """The best 15 bids and asks on Alpaca's crypto venue, with the spread."""
    key = coin_key(key)
    b = cache.get(("c_book", key), 2, lambda: crypto.orderbook(api.get, key, 15))
    bb, ba = (b["bids"][0][0] if b["bids"] else None), (b["asks"][0][0] if b["asks"] else None)
    return dict(b, sym=key, spread=(ba - bb) if bb and ba else None, mid=(ba + bb) / 2 if bb and ba else None)


@app.get("/api/crypto/news/{key}")
def crypto_news(key: str, days: int = 7):
    key = coin_key(key)
    if days not in SESSIONS:
        days = 7
    items = coin_news([key], days)
    return {"sym": key, "days": days, "items": items, "total": len(items),
            "oldest": min((n["time"] for n in items if n.get("time")), default=None)}


# ----------------------------------------------------------------------------- the price 24 hours ago (2026-12-04)
# For the "24 hours" change on the watchlist and the stock page, like the coins' 24-hour change: the latest price against
# the price 24 hours earlier, whatever the session (pre-market, after hours and overnight count).
REF24: dict[str, tuple[datetime, float]] = {}                # symbol -> (the moment read for, price then)
_ref24_busy: set[str] = set()
_ref24_retry: dict[str, float] = {}                           # symbol -> earliest retry after a failed read
_ref24_lock = threading.Lock()


def ref24_cut() -> datetime:
    """24 hours ago, on a 5-minute step (so readings repeat for 5 minutes)."""
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    return now - timedelta(hours=24, minutes=now.minute % 5)


def load_ref24(syms: list[str], cut: datetime) -> None:
    """Each symbol's price at `cut`: the close of the last 5-minute bar that ended by then, from every US exchange (SIP)
    and, 8 pm - 4 am ET and at weekends, the overnight session (Blue Ocean); up to 4 days back for weekends and
    holidays. Split-adjusted, so a split inside the 24 hours doesn't count as a move."""
    try:
        best: dict[str, tuple[str, float]] = {}
        loc = cut.astimezone(NY)
        mins = loc.hour * 60 + loc.minute
        feeds = ["sip"] + (["boats"] if mins >= 20 * 60 or mins < 4 * 60 or loc.weekday() >= 5 else [])
        for feed in feeds:
            token = None
            while True:
                q = {"symbols": ",".join(syms), "timeframe": "5Min", "start": iso(cut - timedelta(days=4)),
                     "end": iso(cut - timedelta(minutes=5)), "limit": 10000, "adjustment": "split", "feed": feed}
                if token:
                    q["page_token"] = token
                js = api.get(f"{DATA}/v2/stocks/bars", q) or {}
                for s, rows in (js.get("bars") or {}).items():
                    if rows:
                        r = max(rows, key=lambda x: x["t"])
                        if s not in best or r["t"] > best[s][0]:
                            best[s] = (r["t"], float(r["c"]))
                token = js.get("next_page_token")
                if not token:
                    break
        with _ref24_lock:
            for s in syms:
                if s in best:
                    REF24[s] = (cut, best[s][1])
    except Exception:
        with _ref24_lock:
            for s in syms:
                _ref24_retry[s] = time.time() + 60
    finally:
        with _ref24_lock:
            _ref24_busy.difference_update(syms)


def ref24(syms: list[str]) -> dict:
    """{symbol: price 24 hours ago}. Symbols read for an earlier moment are read again in the background; meanwhile a
    reading up to 10 minutes old is used, so the 2-second price updates never wait for it."""
    cut, now = ref24_cut(), time.time()
    with _ref24_lock:
        stale = [s for s in syms if (s not in REF24 or REF24[s][0] != cut) and s not in _ref24_busy
                 and _ref24_retry.get(s, 0) <= now]
        _ref24_busy.update(stale)
        out = {s: REF24[s][1] for s in syms if s in REF24 and cut - REF24[s][0] <= timedelta(minutes=10)}
    if stale:
        pool.submit(load_ref24, stale, cut)
    return out


@app.get("/api/quotes")
@crit
def quotes(symbols: str = "", more: str = "", focus: str = ""):
    """Latest prices and the change since the previous official close. Each price is the newest trade among Yahoo's stream, a
    few seconds late ("yahoo"), IEX in real time (src "stream"/"snapshot"), every US exchange ~15 minutes late ("sip") and
    the overnight session ~15 minutes late ("overnight"; 8 pm - 4 am ET). `focus` is streamed first (the open stock page), then `symbols` (index tiles,
    watchlist), then `more`; at most 30 are streamed. `p24` is the price 24 hours earlier, for `focus` and `symbols`."""
    def parse(x):
        return [s.strip().upper() for s in x.split(",") if s.strip()][:80]
    coins = [s for s in dict.fromkeys(parse(focus)[:3] + parse(symbols) + parse(more)) if s in COINS]   # coins: 2026-12-03
    known = assets()                                         # an unknown symbol must not reach the IEX stream's subscription
    f, a, b = ([s for s in xs if s in known] for xs in (parse(focus)[:3], parse(symbols), parse(more)))
    prices.need(f, 0)
    prices.need(a, 1)
    prices.need(b, 2)
    got = prices.prices(list(dict.fromkeys(f + a + b)))
    pc = prev_close_map(list(got))
    p24 = ref24([s for s in dict.fromkeys(f + a) if s in got])    # the open stock page and the watchlist
    out = {}
    for s, q in got.items():
        try:                                                  # Alpaca's trade times have nanoseconds: pandas reads them
            tt = pd.Timestamp(q["t"]).tz_convert(NY)
            ext = not (570 <= tt.hour * 60 + tt.minute < 960)
        except Exception:
            ext = False
        prev = pc.get(s)
        out[s] = {"p": q["p"], "t": q.get("t"), "src": q["src"], "prev": prev, "ext": ext,
                  "chg": (q["p"] / prev - 1) if prev else None, "p24": p24.get(s)}
    out.update(crypto_quotes(coins))
    return {"q": out, "session": session_now(), "stream": prices.status.get("state"), "yahoo": prices.yh_status.get("state"), "v": app_version(),
            "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def app_version() -> str:
    """Changes whenever the dashboard's code does: open pages reload themselves to pick it up (2026-12-06), so an old
    copy of a page (a tab left open, or one the browser brings back with Back) never shows removed cards."""
    def load():
        files = sorted(STATIC.glob("*")) + sorted(STATIC.parent.glob("*.py"))
        return hashlib.md5("".join(f"{p.name}:{p.stat().st_mtime_ns}" for p in files).encode()).hexdigest()[:12]
    return cache.get(("app_version",), 10, load)


def prewarm_watchlist(loop: int) -> None:
    """Make a watchlist stock's page open at once: build its slow cards ahead, three stocks a minute."""
    w = load_watch_stocks()
    if not w:
        return
    for s in dict.fromkeys(w[(loop * 3 + k) % len(w)] for k in range(3)):
        for fn in (stock, analysts, details, earnings_reaction, signal_for, holders, term, profile):
            try:
                fn(s, LAST_DAYS[0]) if fn is stock else fn(s)
            except Exception:
                pass


def yahoo_live() -> None:
    """Yahoo's stories for the watchlist and today's biggest movers into the live news panel (Alpaca's feed stays the fast
    source; Yahoo is read every few minutes)."""
    syms = list(load_watch())
    hit = cache.d.get(("overview", 1))
    if hit:
        syms += [m["sym"] for m in hit[1].get("gainers", [])[:8] + hit[1].get("losers", [])[:8]]
    got = []
    for s in list(dict.fromkeys(list(COINS) + syms))[:33]:          # the coins always: the live news Crypto filter
        got += yahoo_cached(s)
    if got:
        live.add_items(got)


# warm the slow lookups in the background so the first page opens quickly
_load_bars()
earnings_now()
def keep_warm():
    """Keep all five windows ready so the 1D / 7D / 30D / 90D / 1Y buttons switch at once (2026-11-27), and since
    2026-12-01 also the watchlist's stock pages. Runs as background work (page requests go first), and pauses while
    nobody has the dashboard open (20 minutes without a request)."""
    BG.set(True)
    time.sleep(3)
    loop = 0
    while True:
        if time.time() - LAST_USE[0] > 20 * 60:
            time.sleep(30)
            continue
        loop += 1
        syms = set()
        for d in [LAST_DAYS[0]] + [x for x in (7, 1, 30, 90, 365) if x != LAST_DAYS[0]]:
            try:
                ov = refresh(("overview", d), 8 * 60, lambda d=d: build_overview(d), f"overview_{d}.json")
                for part in ("watch", "up", "down", "gainers", "losers"):
                    syms |= {m["sym"] for m in ov.get(part, []) if m.get("sym") and m["sym"] not in COINS}
            except Exception:
                pass
        try:
            ss = sorted(syms)
            for i in range(0, len(ss), 40):
                moves(",".join(ss[i:i + 40]), 7)
        except Exception:
            pass
        for d in (7, 1, 30, 90, 365):
            try:
                refresh(("insiders", d), 2 * 3600 if d >= 90 else 30 * 60, lambda d=d: insiders_build(d), f"insiders_{d}.json")
            except Exception:
                pass
        try:
            prewarm_watchlist(loop)
        except Exception:
            pass
        try:                                                  # company summaries: main page first, then the live-news names
            warm_profiles(sorted(syms | set(load_watch_stocks())), 25)
            u = live.u
            warm_profiles(sorted(u.us_top | u.ca_us) + sorted(yahoo_symbol("TSX", s) for s in u.tsx if s not in u.us_of), 25)
        except Exception:
            pass
        time.sleep(60)


threading.Thread(target=keep_warm, daemon=True).start()


def yahoo_live_loop():
    """Yahoo's stories into the live news panel every 3 minutes while the dashboard is in use. Its own thread since
    2026-12-03 (it was every other round of keep_warm), so the watchlist's and the coins' stories show soon after a start."""
    BG.set(True)
    time.sleep(5)
    while True:
        if time.time() - LAST_USE[0] <= 20 * 60:
            try:
                yahoo_live()
            except Exception:
                pass
        time.sleep(180)


threading.Thread(target=yahoo_live_loop, daemon=True).start()
