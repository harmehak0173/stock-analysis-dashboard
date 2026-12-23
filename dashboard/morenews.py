"""More headlines per stock (added 2026-12-01). Yahoo shows far more news than Alpaca's feed alone: in the 24 hours
before 12:30 pm ET on 2026-12-01, Alpaca's news feed had 1 TSLA headline, Yahoo's news API 65 (Motley Fool, Barron's,
Yahoo Finance, MT Newswires, GuruFocus, 24/7 Wall St., Stocktwits ...) and Nasdaq's news feed another 50 (Zacks,
Fintel, RTTNews ...). This module reads Yahoo and Nasdaq and merges them with Alpaca's feed, dropping repeated stories.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from urllib.parse import urlparse

import requests

from .crypto import yahoo_tag

NASDAQ_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36",
             "Accept": "application/json, text/plain, */*", "Origin": "https://www.nasdaq.com", "Referer": "https://www.nasdaq.com/"}
AGO = re.compile(r"(\d+)\s+(minute|hour|day|week)s?\s+ago", re.I)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tidy(text: str) -> str:
    """Yahoo's feed sometimes has broken curly quotes (U+FFFD): "Tesla\ufffds" -> "Tesla's", "\ufffdProbably\ufffd" -> '"Probably"'."""
    t = re.sub(r"(?<=\w)\ufffd(?=\w)", "'", text or "")
    return re.sub(r"\s+", " ", t.replace("\ufffd", '"')).strip()


def yahoo_news(ysym: str, count: int = 100) -> list[dict]:
    """Yahoo Finance's latest stories for one symbol (about 1-2 days' worth for a busy stock)."""
    import yfinance as yf

    out = []
    for it in yf.Ticker(ysym).get_news(count=count, tab="news") or []:
        c = it.get("content") or it
        t = c.get("pubDate") or c.get("displayTime")
        url = ((c.get("clickThroughUrl") or {}).get("url")) or ((c.get("canonicalUrl") or {}).get("url"))
        title = tidy(c.get("title") or "")
        if not (title and t and url):
            continue
        ticks = [x.get("symbol") for x in ((c.get("finance") or {}).get("stockTickers") or []) if x.get("symbol")]
        out.append({"id": "y:" + str(c.get("id") or it.get("id")), "headline": title, "url": url,
                    "created_at": _iso(datetime.fromisoformat(t.replace("Z", "+00:00"))),
                    "source": (c.get("provider") or {}).get("displayName") or "Yahoo Finance",
                    "symbols": [yahoo_tag(s) for s in ticks], "summary": tidy(c.get("summary") or "")[:300],
                    "video": c.get("contentType") == "VIDEO", "via": "Yahoo"})
    return out


def nasdaq_news(sym: str, limit: int = 50) -> list[dict]:
    """Nasdaq.com's latest articles tagged with the symbol. Nasdaq gives only "5 hours ago", so times are approximate.
    fallback=false (2026-12-02): with true, a thinly covered stock got Nasdaq's general news instead (JEM: 50 articles,
    none about JEM; with false, 4, all tagged JEM)."""
    r = requests.get("https://api.nasdaq.com/api/news/topic/articlebysymbol",
                     params={"q": f"{sym.lower()}|stocks", "offset": 0, "limit": limit, "fallback": "false"},
                     headers=NASDAQ_UA, timeout=20)
    r.raise_for_status()
    rows = (((r.json() or {}).get("data") or {}).get("rows")) or []
    now, out = datetime.now(timezone.utc), []
    for x in rows:
        m = AGO.search(x.get("ago") or "")
        if m:
            n, unit = int(m.group(1)), m.group(2).lower()
            t = now - timedelta(**{unit + "s": n})
        else:
            try:                                              # just a date: call it noon in New York
                t = datetime.strptime(x.get("created", ""), "%b %d, %Y").replace(hour=17, tzinfo=timezone.utc)
            except ValueError:
                continue
        title = (x.get("title") or "").strip()
        if not title:
            continue
        syms = [s.split("|")[0].upper() for s in (x.get("related_symbols") or []) if s.endswith("|stocks")]
        out.append({"id": f"n:{x.get('id')}", "headline": title, "url": "https://www.nasdaq.com" + (x.get("url") or ""),
                    "created_at": _iso(t), "source": x.get("publisher") or "Nasdaq", "symbols": syms,
                    "summary": (x.get("description") or "")[:300], "approx": True, "via": "Nasdaq"})
    return out


# Alpaca's news feed (written by fiscal.ai) links each story to where it was published; that is who gets the credit (2026-12-22:
# they were all labelled "Benzinga", the feed's supplier until 2026).
PUBLISHERS = {"marketscreener.com": "MarketScreener", "globenewswire.com": "GlobeNewswire", "prnewswire.com": "PR Newswire", "moomoo.com": "Moomoo", "futunn.com": "Moomoo",
              "newsfilecorp.com": "Newsfile", "investegate.co.uk": "Investegate", "businesswire.com": "Business Wire", "businesswirechina.com": "Business Wire", "newswire.ca": "Cision Canada",
              "finanzen.ch": "finanzen.ch", "finanzen.net": "finanzen.net", "finanzen.at": "finanzen.at", "morningstar.com": "Morningstar", "barchart.com": "Barchart", "finviz.com": "Finviz",
              "accessnewswire.com": "ACCESS Newswire", "einpresswire.com": "EIN Presswire", "stockanalysis.com": "Stock Analysis", "streetinsider.com": "StreetInsider", "fidelity.com": "Fidelity",
              "nasdaq.com": "Nasdaq", "yahoo.com": "Yahoo Finance", "benzinga.com": "Benzinga", "stocktwits.com": "Stocktwits", "reuters.com": "Reuters", "cnbc.com": "CNBC",
              "bloomberg.com": "Bloomberg", "wsj.com": "WSJ", "barrons.com": "Barron's", "investing.com": "Investing.com", "seekingalpha.com": "Seeking Alpha", "fool.com": "Motley Fool"}


def publisher(url: str | None) -> str:
    host = (urlparse(url or "").hostname or "").lower().removeprefix("www.")
    if not host:
        return "fiscal.ai"
    return next((name for d, name in PUBLISHERS.items() if host == d or host.endswith("." + d)), host)


def story_key(headline: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (headline or "").lower()).strip()[:80]


def merge(*lists: list[dict]) -> list[dict]:
    """One list, newest first; a story seen in an earlier list (Alpaca's feed first) isn't repeated."""
    seen, out = set(), []
    for lst in lists:
        for n in lst or []:
            k = story_key(n.get("headline"))
            if k and k not in seen:
                seen.add(k)
                out.append(n)
    return sorted(out, key=lambda n: n.get("created_at") or "", reverse=True)
