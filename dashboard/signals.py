"""Headline classifier and lean score shared by the dashboard (server.py) and the backtest
(scripts/lean_backtest.py), so both score stocks with the same code.

Lean score (-4 to +4): tone of the window's headlines (+/-2 at most) plus analyst upgrades/downgrades
and price-target changes (+/-2 at most).
Until 2026-11-24 it also counted three trend signals (price vs 50-day average, 50-day vs 200-day
average, 3-month return; +/-1 each, so -7 to +7). They were removed because
over 2017-2026 they did not predict the next week, month or 3 months (scripts/lean_backtest.py
Part A, scripts/odds_research.py). lean_backtest.py's Part B used the old 7-point score.
"""

from __future__ import annotations

import re

from . import headlines

# Names the dashboard always scores (plus the watchlist and the window's biggest movers).
POPULAR = ["NVDA", "TSLA", "AAPL", "AMD", "MU", "INTC", "MSTR", "GOOGL", "AMZN", "MSFT", "META", "NFLX", "AVGO",
           "PLTR", "SOFI", "HOOD", "COIN", "ORCL", "CRM", "ADBE", "COST", "LULU", "NKE", "FDX", "MRVL", "SMCI", "ARM",
           "TSM", "BABA", "UBER", "SHOP", "SNOW", "CRWD", "PANW", "DIS", "BA", "JPM", "BAC", "WMT", "XOM", "LLY", "UNH",
           "GME", "RIVN", "NIO", "SNDK", "WDC", "DELL", "IBM", "MDB", "OKTA", "ZS", "ACN", "GIS", "KMX", "CCL", "DKS",
           "ULTA", "S", "AI", "V", "MA", "JNJ", "PFE", "MRK", "ABBV", "CVX", "KO", "PEP", "MCD", "HD", "CAT", "GS", "C"]
FUND = re.compile(r"(?i)\b(ETF|ETN|fund|daily|[0-9](\.[0-9]+)?x|bull|bear|leveraged|inverse|proshares|direxion|"
                  r"graniteshares|tradr|defiance|t-rex|yieldmax|ishares|spdr|invesco|vaneck|trust)\b")
# Analyst headlines often carry the broker's own ticker ("Citi Lowers Price Target on Salesforce" is tagged C).
BROKERS = {"C": r"Citi", "GS": r"Goldman", "JPM": r"J\.? ?P\.? ?Morgan", "MS": r"Morgan Stanley",
           "BAC": r"BofA|Bank of America", "WFC": r"Wells Fargo", "UBS": r"UBS", "BCS": r"Barclays", "DB": r"Deutsche",
           "RJF": r"Raymond James", "SF": r"Stifel", "JEF": r"Jefferies", "EVR": r"Evercore", "PIPR": r"Piper",
           "MFG": r"Mizuho", "TD": r"TD ", "RY": r"RBC", "BMO": r"BMO", "HSBC": r"HSBC", "NMR": r"Nomura",
           "COWN": r"Cowen", "OPY": r"Oppenheimer", "BNS": r"Scotia", "CM": r"CIBC", "KEY": r"KeyBanc", "TFC": r"Truist"}
ACTS = r"(?:just )?(?:cuts?|slash\w*|rais\w+|lower\w*|trims?|lifts?|hikes?|downgrades|upgrades|adjusts?|maintains?|reiterates?|initiat\w+|" \
       r"starts|resets?|sees|says|warns|calls|\$|price target|target)"


def is_broker(sym: str, h: str) -> bool:
    """The headline of an analyst story names this bank as the one giving the opinion, not as the stock rated
    ("JPMorgan Adjusts Price Target on Bank of America" is about BAC)."""
    b = BROKERS.get(sym)
    if not b or re.search(rf"^\W*(?:{b})\b.{{0,20}}\b(?:downgraded|upgraded) (?:by|to)\b", h):
        return False
    return bool(re.search(rf"^\W*(?:{b})|(?:{b})\w*['\u2019]?s? {ACTS}|\bper (?:{b})", h, re.I))


def classify(n: dict) -> dict:
    """What a story is about and its tone (dashboard/headlines.py). `big`: worth a place among the main headlines."""
    h = n.get("headline", "")
    r = headlines.read(h)
    syms = list(n.get("symbols", []))
    if r.topic == headlines.ANALYST:
        syms = [s for s in syms if not is_broker(s, h)]
    big = not r.ad and (r.tone != 0 or r.topic not in headlines.MINOR | {headlines.ANALYST})
    return {"id": n.get("id"), "headline": h, "url": n.get("url"), "time": n.get("created_at"), "source": n.get("source"),
            "symbols": syms, "slice": n.get("_slice", 0), "tag": r.topic, "tone": r.tone, "analyst": r.analyst, "big": big}


def tone_of(n: dict, sym: str) -> int:
    """A story's tone for one company: its own when the headline names several, else the headline's."""
    return (n.get("tones") or {}).get(sym, n["tone"])


def lean(m: dict, news_items: list[dict], detail: bool = False) -> dict:
    """News lean for one stock: -4 (all negative) to +4 (all positive), with the reasons.
    m only needs "sym". The trend signals were removed on 2026-11-24 (see the module note).
    detail=True (the stock page) adds the headlines behind the score and the counts for each half (2026-12-02)."""
    score, why = 0, []
    mine = []
    for n in news_items:
        if m["sym"] in n["symbols"] and len(n["symbols"]) <= 3:
            t = tone_of(n, m["sym"])
            mine.append(dict(n, tone=t, analyst=t if n["analyst"] else 0))
    t = max(-2, min(2, sum(n["tone"] for n in mine if not n["analyst"])))
    a = max(-2, min(2, sum(n["analyst"] for n in mine)))
    news_pos = sum(1 for n in mine if n["tone"] > 0 and not n["analyst"])
    news_neg = sum(1 for n in mine if n["tone"] < 0 and not n["analyst"])
    raises, cuts = sum(1 for n in mine if n["analyst"] > 0), sum(1 for n in mine if n["analyst"] < 0)
    if t:
        score += t
        why.append(f"news: {news_pos} positive, {news_neg} negative")
    if a:
        score += a
        why.append(f"analysts: {raises} raising, {cuts} cutting")
    pos = sum(1 for n in mine if n["tone"] > 0)          # used to order ties in the lists
    neg = sum(1 for n in mine if n["tone"] < 0)
    out = {"score": score, "why": why, "pos": pos, "neg": neg}
    if detail:
        scored = sorted((n for n in mine if n["tone"] or n["analyst"]), key=lambda n: n.get("time") or "", reverse=True)
        out.update({"tone_pts": t, "analyst_pts": a, "news_pos": news_pos, "news_neg": news_neg, "raises": raises, "cuts": cuts,
                    "neutral": len(mine) - len(scored), "n": len(mine),
                    "items": [{"h": n["headline"], "u": n.get("url"), "t": n.get("time"), "src": n.get("source"),
                               "tone": n["tone"], "analyst": n["analyst"]} for n in scored[:60]]})
    return out


# Insider filings (Form 4): who counts as an insider worth following. Same rules as scripts/insider_backtest.py.
OFFICER = re.compile(r"(?i)\b(?:CEO|CFO|COO|CTO|CAO|CIO|GC|Pres|President|Dir|Director|COB|Chairman|VP|EVP|SVP|"
                     r"Officer|Chief|Treas|Treasurer|Sec|Secretary)\b")
CEO_CFO = re.compile(r"(?i)\b(?:CEO|CFO|Chief Executive|Chief Financial)\b")
