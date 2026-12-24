"""Live prices (added 2026-12-01, so the dashboard keeps up with the market).

Alpaca's free plan delays full-market (SIP) data by 15 minutes but sends real-time trades from the IEX exchange: over
one WebSocket for up to 30 symbols at a time (checked 2026-12-01: a 31st symbol gets "symbol limit exceeded"), and as
REST snapshots for any symbol. IEX handles only a few percent of US volume, so on a quiet stock its last trade can be a
few seconds old or a few cents off the full market; on busy names it moves with the market.

Symbols on screen are ranked: the open stock page first, then the index tiles and the watchlist, then everything else.
The top 30 are streamed; the rest come from snapshots refreshed at most every 5 seconds.

IEX trades little outside 9:30 am - 4 pm, so after the close its last trade can be hours old while other exchanges keep
trading until 8 pm and the overnight session runs from 8 pm to 4 am (on 2026-12-01 at 11:15 pm, SPY's last IEX trade
was $738.82 at 4:16 pm, all exchanges' $739.05 at 8:00 pm, and the overnight session's $736.05 at 11:01 pm). So each
price is also checked against two free feeds that run ~15 minutes late: every US exchange (feed=delayed_sip) and,
in the evening and night, the overnight session (feed=overnight). The newest trade wins and says where it came from.

Since 2026-12-23 Yahoo Finance's stream is a fourth source (src "yahoo"): it covers every symbol on screen, day and night, a
few seconds after the trade. IEX has few trades in small funds, so their price could be up to 15 minutes old. The stream is
unofficial: when it is down or silent, the other three carry on and the newest of their trades is shown.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Callable
from zoneinfo import ZoneInfo

STREAM = "wss://stream.data.alpaca.markets/v2/iex"
SNAPSHOTS = "https://data.alpaca.markets/v2/stocks/snapshots"
LATEST = "https://data.alpaca.markets/v2/stocks/trades/latest"
NY = ZoneInfo("America/New_York")
DELAYED_TTL = 30                                         # seconds between checks of the delayed feeds, per symbol
YAHOO = "wss://streamer.finance.yahoo.com/?version=2"
YAHOO_MAX = 150                                          # symbols on Yahoo's stream at a time


def _ts(t: str | None) -> float:
    """Alpaca's RFC 3339 trade time (up to 9 decimals) as seconds since 1970; 0 if missing."""
    if not t:
        return 0.0
    try:
        return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", t).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


class LivePrices:
    MAX = 30

    def __init__(self, keys: dict, get: Callable, active: Callable[[], bool]):
        self.keys, self.get, self.active = keys, get, active
        self.last: dict[str, tuple[float, str]] = {}          # streamed: symbol -> (price, trade time)
        self.snap: dict[str, tuple[float, float, str]] = {}   # snapshot: symbol -> (fetched at, price, trade time)
        self.dly: dict[str, tuple] = {}                       # delayed feeds: symbol -> (checked at, price, trade time, source)
        self.want: dict[str, list] = {}                      # symbol -> [priority, last asked]
        self.subs: set[str] = set()
        self.lock = threading.Lock()
        self.status = {"state": "starting"}
        self.yh: dict[str, tuple[float, str]] = {}            # Yahoo's stream: symbol -> (price, trade time)
        self.yh_past: dict[str, deque] = {}                   # Yahoo's stream: symbol -> (trade time, price) of the last minutes
        self.yh_status = {"state": "starting"}

    # -- what the pages ask for
    def need(self, syms, prio: int = 1) -> None:
        now = time.time()
        with self.lock:
            for s in syms:
                w = self.want.get(s)
                self.want[s] = [min(prio, w[0]) if w and now - w[1] < 60 else prio, now]

    def _target(self, most: int | None = None) -> set[str]:
        now = time.time()
        with self.lock:
            ranked = sorted((p, -t, s) for s, (p, t) in self.want.items() if now - t < 90)
        return {s for _, _, s in ranked[: most or self.MAX]}

    def prices(self, syms: list[str]) -> dict:
        """Latest trade per symbol: the stream if subscribed, else a snapshot (fetched now if older than 5 s)."""
        now, out, missing = time.time(), {}, []
        with self.lock:
            for s in syms:
                if s in self.subs and s in self.last:
                    p, t = self.last[s]
                    out[s] = {"p": p, "t": t, "src": "stream"}
                    continue
                sn = self.snap.get(s)
                if sn and now - sn[0] < 5:
                    out[s] = {"p": sn[1], "t": sn[2], "src": "snapshot"}
                else:
                    missing.append(s)
        for i in range(0, len(missing), 100):
            chunk = missing[i:i + 100]
            try:
                js = self.get(SNAPSHOTS, {"symbols": ",".join(chunk), "feed": "iex"}) or {}
            except Exception:
                js = {}
            with self.lock:
                for s in chunk:
                    lt = (js.get(s) or {}).get("latestTrade") or {}
                    if lt.get("p"):
                        self.snap[s] = (now, float(lt["p"]), lt.get("t"))
                        out[s] = {"p": float(lt["p"]), "t": lt.get("t"), "src": "snapshot"}
                    elif s in self.snap:                          # keep showing the older value
                        out[s] = {"p": self.snap[s][1], "t": self.snap[s][2], "src": "snapshot"}
        for s, (p, t, src) in self._delayed(syms).items():    # a newer trade elsewhere wins (2026-12-01)
            if s not in out or _ts(t) > _ts(out[s]["t"]):
                out[s] = {"p": p, "t": t, "src": src}
        with self.lock:
            for s in syms:
                y = self.yh.get(s)
                if y and (s not in out or _ts(y[1]) > _ts(out[s]["t"])):
                    out[s] = {"p": y[0], "t": y[1], "src": "yahoo"}
        return out

    def recent(self, sym: str, since: float, until: float) -> list[float]:
        """The prices heard on Yahoo's stream for trades between two moments (seconds since 1970)."""
        with self.lock:
            return [p for t, p in self.yh_past.get(sym, ()) if since <= t <= until]

    def _delayed(self, syms: list[str]) -> dict:
        """Latest trades IEX doesn't see, ~15 minutes late: every US exchange (src "sip") and, from 7:45 pm to 4:30 am ET,
        the overnight session (src "overnight"). Each symbol is checked at most every DELAYED_TTL seconds."""
        now = time.time()
        with self.lock:
            stale = [s for s in syms if now - self.dly.get(s, (0,))[0] > DELAYED_TTL]
        if stale:
            ny = datetime.now(NY)
            mins = ny.hour * 60 + ny.minute
            feeds = ["delayed_sip"] + (["overnight"] if mins >= 19 * 60 + 45 or mins < 4 * 60 + 30 else [])
            best: dict[str, tuple] = {}
            for feed in feeds:
                for i in range(0, len(stale), 100):
                    chunk = stale[i:i + 100]
                    try:
                        js = self.get(LATEST, {"symbols": ",".join(chunk), "feed": feed}) or {}
                    except Exception:
                        continue
                    for s, tr in (js.get("trades") or {}).items():
                        if tr and tr.get("p") and tr.get("t") and (s not in best or _ts(tr["t"]) > _ts(best[s][1])):
                            best[s] = (float(tr["p"]), tr["t"], "sip" if feed == "delayed_sip" else "overnight")
            with self.lock:
                for s in stale:
                    old = self.dly.get(s)
                    self.dly[s] = (now, *best[s]) if s in best else (now, *(old[1:] if old else (None, None, None)))
        with self.lock:
            return {s: self.dly[s][1:] for s in syms if s in self.dly and self.dly[s][1] is not None}

    # -- the stream
    async def _sync(self, ws) -> None:
        while True:
            target = self._target() if self.active() else set()
            with self.lock:
                add, drop = target - self.subs, self.subs - target
            if drop:
                await ws.send(json.dumps({"action": "unsubscribe", "trades": sorted(drop)}))
                with self.lock:
                    self.subs -= drop
            if add:
                await ws.send(json.dumps({"action": "subscribe", "trades": sorted(add)}))
                with self.lock:
                    self.subs |= add
            await asyncio.sleep(1.0)

    async def _stream(self) -> None:
        import websockets

        wait = 2
        while True:
            syncer = None
            try:
                self.status = {"state": "connecting"}
                async with websockets.connect(STREAM, ping_interval=20, ping_timeout=20, open_timeout=20, max_size=None) as ws:
                    await ws.recv()
                    await ws.send(json.dumps({"action": "auth", "key": self.keys["APCA-API-KEY-ID"],
                                              "secret": self.keys["APCA-API-SECRET-KEY"]}))
                    reply = json.loads(await ws.recv())
                    if not any(m.get("msg") == "authenticated" for m in reply):
                        raise RuntimeError(f"not authenticated: {reply}")
                    with self.lock:
                        self.subs = set()
                    self.status = {"state": "live", "since": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
                    wait = 2
                    syncer = asyncio.create_task(self._sync(ws))
                    async for raw in ws:
                        for m in json.loads(raw):
                            if m.get("T") == "t":
                                with self.lock:
                                    self.last[m["S"]] = (float(m["p"]), m.get("t"))
                            elif m.get("T") == "error":
                                if m.get("code") == 405:           # over the symbol limit: stream fewer
                                    self.MAX = max(10, self.MAX - 5)
                                else:
                                    raise RuntimeError(f"{m.get('code')} {m.get('msg')}")
            except Exception as exc:
                msg = str(exc)
                self.status = {"state": "retrying", "note": msg[:160]}
                await asyncio.sleep(60 if "406" in msg or "limit" in msg else wait)
                wait = min(60, wait * 2)
            finally:
                if syncer:
                    syncer.cancel()
                with self.lock:
                    self.subs = set()

    # -- Yahoo's stream (share classes are written BRK-B there, BRK.B here)
    async def _yahoo_sync(self, ws) -> None:
        subs, told = set(), 0.0
        while True:
            target = self._target(YAHOO_MAX) if self.active() else set()
            if subs - target:
                await ws.send(json.dumps({"unsubscribe": sorted(s.replace(".", "-") for s in subs - target)}))
            if target - subs or (target and time.time() - told > 15):      # repeated every 15 seconds, or Yahoo stops sending
                await ws.send(json.dumps({"subscribe": sorted(s.replace(".", "-") for s in target)}))
                told = time.time()
            subs = target
            await asyncio.sleep(1.0)

    def _yahoo_message(self, raw: str) -> None:
        from google.protobuf.json_format import MessageToDict
        from yfinance.pricing_pb2 import PricingData

        body = json.loads(raw).get("message")
        if not body:
            return
        d = PricingData()
        d.ParseFromString(base64.b64decode(body))
        m = MessageToDict(d, preserving_proto_field_name=True)
        s, p, ms = str(m.get("id") or "").replace("-", "."), float(m.get("price") or 0), int(m.get("time") or 0)
        if not s or p <= 0 or not 0 < ms / 1000 <= time.time() + 60:
            return
        t = datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        with self.lock:
            if s not in self.yh or t >= self.yh[s][1]:
                self.yh[s] = (p, t)
            self.yh_past.setdefault(s, deque(maxlen=3000)).append((ms / 1000, p))

    async def _yahoo_stream(self) -> None:
        import websockets

        wait = 2
        while True:
            syncer = None
            try:
                async with websockets.connect(YAHOO, ping_interval=20, ping_timeout=20, open_timeout=20, max_size=None) as ws:
                    self.yh_status = {"state": "live"}
                    syncer = asyncio.create_task(self._yahoo_sync(ws))
                    async for raw in ws:
                        wait = 2
                        try:
                            self._yahoo_message(raw)
                        except Exception:                      # one unreadable message doesn't end the stream
                            continue
                self.yh_status = {"state": "retrying", "note": "closed"}
            except Exception as exc:
                self.yh_status = {"state": "retrying", "note": str(exc)[:160]}
            finally:
                if syncer:
                    syncer.cancel()
            await asyncio.sleep(wait)
            wait = min(300, wait * 2)

    def start(self) -> None:
        for stream in (self._stream, self._yahoo_stream):
            threading.Thread(target=lambda f=stream: asyncio.run(f()), daemon=True).start()
