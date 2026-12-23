"""Crypto (added 2026-12-03): Bitcoin, Ether and Solana, for watching.

Live prices, intraday bars and the order book come from Alpaca's crypto data: free, real time and around the clock. It is
Alpaca's own crypto venue, whose prices track the wider market but whose volume is a small slice of it. The live price is
the midpoint of the best bid and ask (see latest()). Daily history comes from Yahoo Finance, which covers the whole market:
Alpaca's own daily highs and lows can be far off (see yahoo_daily()), so its intraday wicks are held to each day's
market-wide range too (clip()). Headlines come from Yahoo Finance as well, because Alpaca's news feed carries almost no
crypto stories (none tagged BTCUSD, ETHUSD or SOLUSD in the week to 2026-12-03). No buy/sell signal: the crypto tests of
2026-11-14 found hourly rules and dip-buying lost money.

Coins are keyed BTCUSD, ETHUSD and SOLUSD (the way news feeds tag them): "BTC" alone is also a US-listed fund.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

COINS = {"BTCUSD": {"pair": "BTC/USD", "short": "BTC", "name": "Bitcoin", "yahoo": "BTC-USD"},
         "ETHUSD": {"pair": "ETH/USD", "short": "ETH", "name": "Ether", "yahoo": "ETH-USD"},
         "SOLUSD": {"pair": "SOL/USD", "short": "SOL", "name": "Solana", "yahoo": "SOL-USD"}}
BY_SHORT = {c["short"]: k for k, c in COINS.items()}
BY_PAIR = {c["pair"]: k for k, c in COINS.items()}
BASE = "https://data.alpaca.markets/v1beta3/crypto/us"


def iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def ts(t: str) -> float:
    """An Alpaca time ("2026-12-03T20:55:11.123456789Z") as seconds since 1970."""
    t = t.replace("Z", "+00:00")
    if "." in t:
        head, rest = t.split(".", 1)
        frac, tz = rest[:-6], rest[-6:]
        t = f"{head}.{frac[:6]}{tz}"
    return datetime.fromisoformat(t).timestamp()


def latest(get: Callable, keys: list[str]) -> dict:
    """The latest price per coin: {key: (price, time)}, the midpoint of the best bid and ask. Alpaca's venue trades only
    now and then: on 2026-12-03 Solana's last trade there was 4 minutes old and 1.6% below Coinbase's price, while the
    quotes updated every second and their midpoints were within about 0.1% of Coinbase's. The last trade fills in when
    a quote is missing or its spread is over 2%."""
    pairs = [COINS[k]["pair"] for k in keys if k in COINS]
    if not pairs:
        return {}
    js = get(f"{BASE}/latest/quotes", {"symbols": ",".join(pairs)}) or {}
    out = {}
    for p, q in (js.get("quotes") or {}).items():
        if p in BY_PAIR and q:
            bp, ap = float(q.get("bp") or 0), float(q.get("ap") or 0)
            if bp > 0 and ap >= bp and (ap - bp) / ap < 0.02:
                out[BY_PAIR[p]] = ((bp + ap) / 2, q.get("t"))
    missing = [COINS[k]["pair"] for k in keys if k in COINS and k not in out]
    if missing:
        js = get(f"{BASE}/latest/trades", {"symbols": ",".join(missing)}) or {}
        out.update({BY_PAIR[p]: (float(t["p"]), t.get("t")) for p, t in (js.get("trades") or {}).items()
                    if p in BY_PAIR and t and t.get("p")})
    return out


def bars(get: Callable, keys: list[str], timeframe: str, start: datetime, end: datetime | None = None) -> dict:
    """Bars per coin from `start`, every page: {key: [{t, o, h, l, c, v, vw, n}, ...]} oldest first."""
    pairs = [COINS[k]["pair"] for k in keys if k in COINS]
    out: dict[str, list] = {k: [] for k in keys if k in COINS}
    token = None
    while pairs:
        p = {"symbols": ",".join(pairs), "timeframe": timeframe, "start": iso(start), "limit": 10000}
        if end:
            p["end"] = iso(end)
        if token:
            p["page_token"] = token
        js = get(f"{BASE}/bars", p) or {}
        for pair, rows in (js.get("bars") or {}).items():
            if pair in BY_PAIR:
                out[BY_PAIR[pair]].extend(rows)
        token = js.get("next_page_token")
        if not token:
            break
    for k in out:
        out[k] = tidy(sorted(out[k], key=lambda r: r["t"]))
    return out


def tidy(rows: list[dict]) -> list[dict]:
    """Alpaca's bars without the venue's worst prints. Its daily bars since 2021 (checked 2026-12-03) have Bitcoin trading
    at $8,200 on 2021-10-21, Ether at $999 on 2023-08-17 and $789 on 2025-04-07, Solana at $90.92 on 2023-05-23 (all far
    from the day's other prices), and Solana's first bar after its 13-month gap (July 2023 - August 2024) opening at the
    stale 2023 price. A wick more than 50% above the bar's body or a third below it is cut back to the body, and a bar
    that follows more than a week without bars opens at its close. Real crashes stay: Bitcoin's low on 2021-05-19 was 18%
    under that day's close."""
    out, prev = [], None
    for r in rows:
        r = dict(r)
        o, h, lo, c = float(r["o"]), float(r["h"]), float(r["l"]), float(r["c"])
        t = ts(r["t"])
        if prev is not None and t - prev > 7 * 86400:
            o = c
        top, bot = max(o, c), min(o, c)
        if h > 1.5 * top:
            h = top
        if lo < bot / 1.5:
            lo = bot
        r.update(o=o, h=max(h, top), l=min(lo, bot))
        out.append(r)
        prev = t
    return out


def yahoo_daily(keys: list[str], start: str = "2014-01-01") -> tuple[dict, dict]:
    """Yahoo Finance's daily bars per coin, {key: [{t, o, h, l, c, v}, ...]} oldest first with `v` in US dollars, and its
    24-hour dollar volume per coin. Yahoo's figures cover the whole market. Checked 2026-12-03 against Coinbase's daily
    bars over 1,200 days: the typical gap was 0.02-0.05% for closes and 0.04-0.2% for highs and lows, while Alpaca's own
    daily highs and lows were often 3-30% outside the day's market-wide range, recent days included (Solana's high on
    2026-11-23: 14.9% above Yahoo's). Bitcoin's history starts in September 2014, Ether's in November
    2017 and Solana's in April 2020. A coin Yahoo doesn't return is left out."""
    import yfinance as yf
    rows, vol = {}, {}
    for k in keys:
        if k not in COINS:
            continue
        try:
            tk = yf.Ticker(COINS[k]["yahoo"])
            df = tk.history(start=start, interval="1d", auto_adjust=False)
            meta = tk.history_metadata or {}
        except Exception:
            continue
        df = df.dropna(subset=["Open", "High", "Low", "Close"]) if df is not None else None
        if df is None or df.empty:
            continue
        rows[k] = [{"t": i.strftime("%Y-%m-%dT00:00:00Z"), "o": float(r.Open), "h": float(r.High), "l": float(r.Low),
                    "c": float(r.Close), "v": float(r.Volume or 0)} for i, r in zip(df.index, df.itertuples())]
        vol[k] = meta.get("regularMarketVolume")
    return rows, vol


def weekly(rows: list[dict]) -> list[dict]:
    """Daily bars rolled into weeks that start on Monday (UTC)."""
    out: list[dict] = []
    for r in rows:
        d = datetime.fromisoformat(r["t"][:10])
        wk = (d - timedelta(days=d.weekday())).strftime("%Y-%m-%dT00:00:00Z")
        if out and out[-1]["t"] == wk:
            w = out[-1]
            w.update(h=max(w["h"], r["h"]), l=min(w["l"], r["l"]), c=r["c"], v=w["v"] + r["v"])
        else:
            out.append({"t": wk, "o": r["o"], "h": r["h"], "l": r["l"], "c": r["c"], "v": r["v"]})
    return out


def day_ranges(rows: list[dict], fetched: float) -> dict:
    """{UTC date: (high, low)} from daily bars, for the days that had ended when the bars were fetched (`fetched`, seconds;
    a day's bar is taken as settled 15 minutes after midnight UTC)."""
    return {r["t"][:10]: (float(r["h"]), float(r["l"])) for r in rows if ts(r["t"]) + 86400 + 900 <= fetched}


def clip(rows: list[dict], ranges: dict) -> list[dict]:
    """Intraday bars with each wick cut back to its UTC day's market-wide high and low (`ranges`, from day_ranges()).
    Over the month to 2026-12-03, 37 wicks of Solana's 722 hourly bars on Alpaca reached more than 0.2% beyond Yahoo's
    daily range (one high by 14.9%), against 4 of Bitcoin's and 3 of Ether's; the bars' opens and closes stayed inside."""
    out = []
    for r in rows:
        rg = ranges.get(r["t"][:10])
        if rg and (r["h"] > rg[0] or r["l"] < rg[1]):
            top, bot = max(r["o"], r["c"]), min(r["o"], r["c"])
            r = dict(r, h=max(min(r["h"], rg[0]), top), l=min(max(r["l"], rg[1]), bot))
        out.append(r)
    return out


def catch_up(daily: list[dict], recent: list[dict], fetched: float) -> list[dict]:
    """Daily bars (fetched at `fetched`, seconds) with the days that hadn't ended by then brought up to date from recent
    intraday bars, oldest first: each such day's high and low take in the intraday bars and its close becomes the latest
    one; a day the daily bars lack is added, its volume unknown (0). The cached daily bars are not changed."""
    out, pos, copied = list(daily), {r["t"][:10]: i for i, r in enumerate(daily) if i >= len(daily) - 3}, set()
    for b in recent:
        d = b["t"][:10]
        if ts(d + "T00:00:00Z") + 86400 + 900 <= fetched:      # the daily bars had this day in full
            continue
        if d in pos:
            i = pos[d]
            if i not in copied:
                out[i] = dict(out[i])
                copied.add(i)
            r = out[i]
            r.update(h=max(r["h"], b["h"]), l=min(r["l"], b["l"]), c=b["c"])
        elif not out or d > out[-1]["t"][:10]:
            out.append({"t": d + "T00:00:00Z", "o": b["o"], "h": b["h"], "l": b["l"], "c": b["c"], "v": 0.0})
            pos[d] = len(out) - 1
            copied.add(pos[d])
    return out


def price_at(rows: list[dict], when: float) -> float | None:
    """The close of the last bar that started at or before `when` (seconds), from bars oldest first."""
    best = None
    for r in rows:
        if ts(r["t"]) <= when:
            best = r
        else:
            break
    return float(best["c"]) if best else (float(rows[0]["o"]) if rows else None)


def orderbook(get: Callable, key: str, depth: int = 15) -> dict:
    """The best `depth` bids and asks: prices and sizes (in coins)."""
    pair = COINS[key]["pair"]
    js = get(f"{BASE}/latest/orderbooks", {"symbols": pair}) or {}
    ob = (js.get("orderbooks") or {}).get(pair) or {}
    bids = sorted(ob.get("b") or [], key=lambda x: -float(x["p"]))[:depth]
    asks = sorted(ob.get("a") or [], key=lambda x: float(x["p"]))[:depth]
    return {"t": ob.get("t"), "bids": [[float(x["p"]), float(x["s"])] for x in bids],
            "asks": [[float(x["p"]), float(x["s"])] for x in asks]}


def change_24h(get: Callable, keys: list[str]) -> dict:
    """{key: change over the last 24 hours} from the latest price (see latest()) and the 5-minute bars (for news chips)."""
    keys = [k for k in keys if k in COINS]
    if not keys:
        return {}
    now = datetime.now(timezone.utc)
    last = latest(get, keys)
    hist = bars(get, keys, "5Min", now - timedelta(hours=25))
    out = {}
    for k in keys:
        ref = price_at(hist.get(k) or [], now.timestamp() - 86400)
        out[k] = (last[k][0] / ref - 1) if k in last and ref else None
    return out


def yahoo_tag(s: str) -> str:
    """Yahoo's tickers as the dashboard keys them: crypto "BTC-USD" -> "BTCUSD", share classes "BRK-B" -> "BRK.B"."""
    return s[:-4] + "USD" if s.endswith("-USD") else s.replace("-", ".")


def no_spikes(rows: list[dict], most: float = 0.015) -> list[dict]:
    """Bars without the false prints of a thin venue: a low (high) more than `most` beyond the bar's own open and close and both
    neighbours' lows (highs) is brought back to theirs. ETH's 24-hour low showed $1,396 on 2026-12-22; Coinbase's was $1,444."""
    out = []
    for i, r in enumerate(rows):
        near = [x for x in (rows[i - 1] if i else None, rows[i + 1] if i + 1 < len(rows) else None) if x]
        o, c, h, l = (float(r[k]) for k in "ochl")
        floor, roof = min([o, c] + [float(x["l"]) for x in near]), max([o, c] + [float(x["h"]) for x in near])
        out.append(dict(r, l=floor if l < floor * (1 - most) else l, h=roof if h > roof * (1 + most) else h))
    return out
