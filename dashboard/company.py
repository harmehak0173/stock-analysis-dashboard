"""Company facts for the stock pages (added 2026-11-27):
  - A short summary of what each company does: the company's own business description from
    Yahoo Finance, cut to its first sentence or two, plus sector, industry, headquarters, staff and website. Funds get
    a plain-English line (Yahoo's fund texts are legal boilerplate).
  - What Wall Street analysts and the company itself expect:
    Yahoo's analyst consensus (price targets, ratings, earnings and revenue estimates, each firm's latest call), a
    track record of the past price targets on that stock, and the company's own forecasts ("guidance") from
    headlines from Alpaca's feed.
Nothing here is a tested buy/sell signal; the pages say so.
"""

from __future__ import annotations

import math
import re
import calendar as _cal
from datetime import date, datetime, timedelta, timezone

import pandas as pd

# ----------------------------------------------------------------------------- what the company or fund does
FUND_ABOUT = {
    "SPY": "Tracks the S&P 500: the 500 largest US companies.",
    "VOO": "Tracks the S&P 500: the 500 largest US companies (Vanguard).",
    "IVV": "Tracks the S&P 500: the 500 largest US companies (iShares).",
    "VTI": "Holds almost every US-listed company, large and small (Vanguard).",
    "QQQ": "Tracks the Nasdaq-100: the 100 largest non-financial companies on the Nasdaq exchange, heavy in technology.",
    "QQQM": "Tracks the Nasdaq-100: the 100 largest non-financial companies on the Nasdaq exchange, heavy in technology.",
    "IWM": "Tracks the Russell 2000: about 2,000 smaller US companies.",
    "DIA": "Tracks the Dow Jones Industrial Average: 30 large US companies, weighted by share price.",
    "MDY": "Tracks the S&P MidCap 400: 400 mid-size US companies.",
    "RSP": "Holds the S&P 500 companies in equal amounts, so smaller members count as much as the giants.",
    "QLD": "Aims for 2x the Nasdaq-100's move each day (leveraged; it resets daily, so over weeks it drifts away from 2x).",
    "TQQQ": "Aims for 3x the Nasdaq-100's move each day (leveraged; it resets daily, so over weeks it drifts away from 3x).",
    "SQQQ": "Aims for -3x the Nasdaq-100's move each day: it rises when the Nasdaq-100 falls (resets daily).",
    "PSQ": "Aims for -1x the Nasdaq-100's move each day: it rises when the Nasdaq-100 falls.",
    "SSO": "Aims for 2x the S&P 500's move each day (leveraged; resets daily).",
    "UPRO": "Aims for 3x the S&P 500's move each day (leveraged; resets daily).",
    "SPXL": "Aims for 3x the S&P 500's move each day (leveraged; resets daily).",
    "SPXS": "Aims for -3x the S&P 500's move each day: it rises when the S&P 500 falls (resets daily).",
    "SH": "Aims for -1x the S&P 500's move each day: it rises when the S&P 500 falls.",
    "SOXL": "Aims for 3x the daily move of a US semiconductor (chip) index (leveraged; resets daily).",
    "SOXS": "Aims for -3x the daily move of a US semiconductor index: it rises when chip stocks fall (resets daily).",
    "SMH": "Holds about 25 of the largest chip makers and chip-equipment companies.",
    "SOXX": "Tracks a US semiconductor index: about 30 chip companies.",
    "TLT": "US government (Treasury) bonds with more than 20 years to maturity.",
    "IEF": "US government (Treasury) bonds with 7 to 10 years to maturity.",
    "SHY": "US government (Treasury) bonds with 1 to 3 years to maturity.",
    "BIL": "US Treasury bills maturing in 1 to 3 months: close to cash.",
    "SGOV": "US Treasury bills maturing in under 3 months: close to cash.",
    "AGG": "Investment-grade US bonds: government, corporate and mortgage.",
    "LQD": "Investment-grade US corporate bonds.",
    "HYG": "High-yield (junk) US corporate bonds.",
    "GLD": "Holds physical gold bars, so it moves with the gold price.",
    "IAU": "Holds physical gold bars, so it moves with the gold price.",
    "SLV": "Holds physical silver, so it moves with the silver price.",
    "USO": "Oil futures contracts, so it follows short-term crude oil prices.",
    "DBC": "Commodity futures: oil, natural gas, metals and crops.",
    "VNQ": "US real estate investment trusts (REITs): companies that own property.",
    "XLK": "The technology companies in the S&P 500.",
    "XLF": "The banks, insurers and other financial companies in the S&P 500.",
    "XLE": "The oil and gas companies in the S&P 500.",
    "XLV": "The health-care companies in the S&P 500.",
    "XLY": "The consumer discretionary companies in the S&P 500 (retail, cars, travel).",
    "XLP": "The consumer staples companies in the S&P 500 (food, drinks, household goods).",
    "XLI": "The industrial companies in the S&P 500 (machinery, airlines, defence, transport).",
    "XLB": "The materials companies in the S&P 500 (chemicals, metals, mining, packaging).",
    "XLU": "The utility companies in the S&P 500 (electricity, gas, water).",
    "XLRE": "The real estate companies in the S&P 500.",
    "XLC": "The communication companies in the S&P 500 (internet, media, telecoms).",
    "EFA": "Large companies in developed markets outside North America: Europe, Japan, Australia.",
    "EEM": "Large and mid-size companies in emerging markets such as China, India, Taiwan and Brazil.",
    "VEA": "Companies in developed markets outside the US (Vanguard).",
    "VWO": "Companies in emerging markets (Vanguard).",
    "EWZ": "Large and mid-size Brazilian companies.",
    "EWC": "Large and mid-size Canadian companies, priced in US dollars.",
    "EWJ": "Large and mid-size Japanese companies.",
    "EWU": "Large and mid-size UK companies.",
    "EWG": "Large and mid-size German companies.",
    "EWY": "Large and mid-size South Korean companies.",
    "EWT": "Large and mid-size Taiwanese companies.",
    "FXI": "The 50 largest Chinese companies listed in Hong Kong.",
    "INDA": "Large and mid-size Indian companies.",
    "ARKK": "An actively managed fund betting on 'disruptive innovation' companies.",
    "XIU.TO": "Tracks the S&P/TSX 60: Canada's 60 largest companies (in C$).",
    "XIC.TO": "Tracks the S&P/TSX Composite: about 220 Canadian companies (in C$).",
    "ZCN.TO": "Tracks the S&P/TSX Composite: about 220 Canadian companies (in C$).",
    "VCN.TO": "Holds most of the Canadian stock market (in C$).",
    "ZEB.TO": "Canada's six big banks in equal amounts (in C$).",
    "XFN.TO": "Canadian banks, insurers and other financial companies (in C$).",
    "XEG.TO": "Canadian oil and gas companies (in C$).",
    "XGD.TO": "Gold-mining companies, mostly Canadian (in C$).",
    "XQQ.TO": "Tracks the Nasdaq-100, with the US dollar hedged back to C$.",
    "XSP.TO": "Tracks the S&P 500, with the US dollar hedged back to C$.",
    "VFV.TO": "Tracks the S&P 500, priced in C$ (not currency hedged).",
    "ZSP.TO": "Tracks the S&P 500, priced in C$ (not currency hedged).",
    "XEQT.TO": "A one-fund portfolio of stocks from Canada, the US and abroad (in C$).",
    "VEQT.TO": "A one-fund portfolio of stocks from Canada, the US and abroad (in C$).",
    "XBB.TO": "Investment-grade Canadian bonds (in C$).",
}
LEV_NAME = [  # fund names -> (multiple, underlying); e.g. "Direxion Daily MU Bull 2X Shares", "GraniteShares 2x Long NVDA Daily ETF"
    re.compile(r"(?i)\b(?P<u>[A-Z]{1,5})\s+(?P<dir>bull|bear)\s+(?P<x>\d(?:\.\d+)?)x\b"),
    re.compile(r"(?i)\b(?P<x>\d(?:\.\d+)?)x\s+(?P<dir>long|short|inverse)\s+(?P<u>[A-Z]{1,5})\b"),
    re.compile(r"(?i)\b(?P<dir>long|short|inverse)\s+(?P<u>[A-Z]{1,5})\s+(?:daily\s+)?(?P<x>\d(?:\.\d+)?)x\b"),
]
ABBR = re.compile(r"(?:\b(?:Inc|Corp|Co|Cos|Ltd|Mr|Mrs|Ms|Dr|St|No|Nos|Jr|Sr|vs|approx|etc|Bros|Mfg|Intl|Ave|Blvd|Mt|Ft|"
                  r"Pty|Ltda|plc|Ph|ft|sq|Govt)|\b(?:U\.S|U\.K|S\.A|N\.V|L\.P|e\.g|i\.e|S\.p\.A|A\.G|S\.E|N\.A|D\.C))\.$")


def tidy(text: str) -> str:
    t = re.sub(r"(?<=\w)�(?=\w)", "'", text or "")    # Yahoo's broken apostrophes ("fund�s")
    return re.sub(r"\s+", " ", t.replace("�", "")).strip()


def sentences(text: str) -> list[str]:
    out: list[str] = []
    for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])", tidy(text)):
        if out and ABBR.search(out[-1]):
            out[-1] += " " + part
        else:
            out.append(part)
    return [s for s in out if s]


def short_text(text: str, limit: int = 230) -> str:
    s = sentences(text)
    if not s:
        return ""
    out = s[0]
    if len(out) < 100 and len(s) > 1 and len(out) + len(s[1]) <= limit + 70:
        out += " " + s[1]
    if len(out) > limit + 70:
        out = out[:limit].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return out


def leveraged(name: str) -> tuple[float, str, bool] | None:
    for pat in LEV_NAME:
        m = pat.search(name or "")
        if m:
            inverse = m.group("dir").lower() in ("bear", "short", "inverse")
            return float(m.group("x")), m.group("u").upper(), inverse
    return None


def make_profile(sym: str, ysym: str, name: str, info: dict) -> dict:
    """One profile from Yahoo's quote summary (`yf.Ticker(ysym).info`)."""
    kind = "fund" if str(info.get("quoteType", "")).upper() in ("ETF", "MUTUALFUND") else "stock"
    full = tidy(info.get("longBusinessSummary") or "")
    nm = name or info.get("longName") or info.get("shortName") or sym
    about, under = "", None
    if kind == "fund":
        about = FUND_ABOUT.get(sym) or FUND_ABOUT.get(ysym) or ""
        lev = leveraged(nm)
        if not about and lev:
            x, under, inv = lev
            about = (f"Aims for {'-' if inv else ''}{x:g}x {under}'s move each day ({'inverse' if inv else 'leveraged'} "
                     f"single-stock fund; it resets daily, so over weeks it drifts away from {'-' if inv else ''}{x:g}x).")
        elif lev:
            under = lev[1]
        if not about:
            cat = info.get("category")
            first = short_text(re.sub(r"(?i)^the fund,? under normal circumstances,? ", "The fund ", full), 200)
            about = (f"Fund ({cat}). " if cat else "Fund. ") + first
    else:
        about = short_text(full)
    hq = ", ".join(x for x in (info.get("city"), info.get("state") if info.get("country") == "United States" else None,
                               info.get("country")) if x)
    return {"sym": sym, "yahoo": ysym, "name": nm, "kind": kind, "about": about.strip(), "full": full,
            "sector": info.get("sector"), "industry": info.get("industry"), "category": info.get("category"),
            "employees": info.get("fullTimeEmployees"), "website": info.get("website"), "hq": hq or None,
            "underlying": under, "currency": info.get("currency"), "source": "Yahoo Finance",
            "fetched": datetime.now().date().isoformat()}


# ----------------------------------------------------------------------------- Wall Street analysts
PERIODS = {"0q": "Next report", "+1q": "Report after", "0y": "This fiscal year", "+1y": "Next fiscal year"}
ACTIONS = {"up": "Upgrade", "down": "Downgrade", "init": "Starts coverage", "main": "Keeps rating", "reit": "Repeats rating"}


def _f(x):
    try:
        x = float(x)
        return None if math.isnan(x) or math.isinf(x) else x
    except (TypeError, ValueError):
        return None


def _rows(df: pd.DataFrame | None, cols: list[str]) -> list[dict]:
    if df is None or not isinstance(df, pd.DataFrame) or df.empty:
        return []
    out = []
    for idx, r in df.iterrows():
        row = {"period": str(idx), "label": PERIODS.get(str(idx), str(idx))}
        for c in cols:
            row[c] = _f(r.get(c))
        if isinstance(r.get("currency"), str):               # some foreign companies' estimates aren't in dollars
            row["currency"] = r["currency"]
        out.append(row)
    return out


def _day(ts) -> date | None:
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).date() if ts else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _months_on(d: date, n: int) -> date:
    """The same day n months later (the month's last day if it is shorter)."""
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, _cal.monthrange(y, m)[1]))


def period_ends(info: dict) -> dict:
    """When each estimate period ends. Yahoo's rows are relative ("0q" = the next quarter to be reported, "0y" = the
    fiscal year after the last reported one), so they follow the last reported quarter and fiscal year: checked
    2026-12-01 on META, NVDA, AAPL, ZS, TSLA, MU and DELL against their next report dates."""
    q, y = _day(info.get("mostRecentQuarter")), _day(info.get("lastFiscalYearEnd"))
    out = {}
    if q:
        out["0q"], out["+1q"] = _months_on(q, 3).isoformat(), _months_on(q, 6).isoformat()
    if y:
        out["0y"], out["+1y"] = _months_on(y, 12).isoformat(), _months_on(y, 24).isoformat()
    return out


def yahoo_analysts(ysym: str) -> tuple[dict, pd.DataFrame]:
    """Consensus targets, ratings, estimates and each firm's calls from Yahoo, plus the full call history."""
    import yfinance as yf

    t = yf.Ticker(ysym)
    info = t.info or {}
    pt = t.analyst_price_targets or {}
    try:
        rec = t.recommendations
    except Exception:
        rec = None
    try:
        ud = t.upgrades_downgrades
    except Exception:
        ud = None
    ud = ud.sort_index(ascending=False) if isinstance(ud, pd.DataFrame) and not ud.empty else pd.DataFrame()
    out = {"price": _f(pt.get("current")) or _f(info.get("currentPrice")), "currency": info.get("currency"),
           "mean": _f(pt.get("mean")), "median": _f(pt.get("median")), "high": _f(pt.get("high")),
           "low": _f(pt.get("low")), "n": info.get("numberOfAnalystOpinions"), "rating": info.get("averageAnalystRating"),
           "key": info.get("recommendationKey"), "score": _f(info.get("recommendationMean")), "period_end": period_ends(info)}
    try:                                                     # the next report date, for the "Next report" row
        ed = (t.calendar or {}).get("Earnings Date") or []
        out["next_report"] = pd.Timestamp(ed[0]).date().isoformat() if ed else None
    except Exception:
        out["next_report"] = None
    out["ratings"] = []
    if isinstance(rec, pd.DataFrame) and not rec.empty:
        for _, r in rec.iterrows():
            out["ratings"].append({"period": str(r.get("period")), **{k: int(r.get(k) or 0) for k in
                                   ("strongBuy", "buy", "hold", "sell", "strongSell")}})
    calls = []
    for ts, r in ud.head(25).iterrows():
        calls.append({"date": pd.Timestamp(ts).date().isoformat(), "firm": r.get("Firm"),
                      "action": ACTIONS.get(str(r.get("Action")), str(r.get("Action") or "")),
                      "to": r.get("ToGrade") or None, "from": r.get("FromGrade") or None,
                      "target": _f(r.get("currentPriceTarget")) or None, "prior": _f(r.get("priorPriceTarget")) or None,
                      "pt_action": r.get("priceTargetAction") or None})
    out["calls"] = calls
    # The newest call per firm: what each firm says now.
    firms = {}
    for ts, r in ud.iterrows():
        f = r.get("Firm")
        if f and f not in firms and (_f(r.get("currentPriceTarget")) or 0) > 0:
            firms[f] = {"firm": f, "date": pd.Timestamp(ts).date().isoformat(), "rating": r.get("ToGrade") or None,
                        "target": _f(r.get("currentPriceTarget"))}
    out["firms_now"] = sorted(firms.values(), key=lambda x: x["date"], reverse=True)[:30]
    for name, attr, cols in (("eps", "earnings_estimate", ["avg", "low", "high", "numberOfAnalysts", "yearAgoEps", "growth"]),
                             ("revenue", "revenue_estimate", ["avg", "low", "high", "numberOfAnalysts", "yearAgoRevenue", "growth"]),
                             ("eps_trend", "eps_trend", ["current", "7daysAgo", "30daysAgo", "60daysAgo", "90daysAgo"])):
        try:
            out[name] = _rows(getattr(t, attr), cols)
        except Exception:
            out[name] = []
    try:
        sp = t.splits
        out["_splits"] = sp if isinstance(sp, pd.Series) else pd.Series(dtype=float)
    except Exception:
        out["_splits"] = pd.Series(dtype=float)
    return out, ud


def target_record(ud: pd.DataFrame, px: pd.DataFrame, splits: pd.Series) -> dict | None:
    """How past 12-month price targets on this stock turned out. `px`: split-adjusted daily high/low/close;
    Yahoo's targets are in the dollars of the day they were set, so each is divided by any later stock split."""
    if ud is None or ud.empty or px is None or px.empty:
        return None
    sp = splits.copy() if splits is not None else pd.Series(dtype=float)
    if len(sp):
        sp.index = pd.DatetimeIndex(sp.index).tz_localize(None) if pd.DatetimeIndex(sp.index).tz is not None \
            else pd.DatetimeIndex(sp.index)
    ix = px.index
    cutoff = ix[-1] - pd.Timedelta(days=365)
    rows = []
    for ts, r in ud.sort_index().iterrows():
        tgt = _f(r.get("currentPriceTarget"))
        if not tgt or tgt <= 0:
            continue
        d = pd.Timestamp(ts)
        d = d.tz_localize(None) if d.tzinfo is not None else d
        if d.normalize() < ix[0] or d.normalize() > cutoff:
            continue
        factor = float(sp[sp.index > d].prod()) if len(sp) else 1.0
        T = tgt / (factor or 1.0)
        i0 = ix.searchsorted(d.normalize())
        if i0 >= len(ix):
            continue
        p0 = float(px["c"].iloc[i0])
        j = ix.searchsorted(d.normalize() + pd.Timedelta(days=365), side="right")
        win = px.iloc[i0 + 1:j]
        if len(win) < 200 or p0 <= 0:
            continue
        up = T >= p0
        hit = bool(win["h"].max() >= T) if up else bool(win["l"].min() <= T)
        p1 = float(win["c"].iloc[-1])
        rows.append({"date": d.date(), "firm": r.get("Firm"), "target": T, "p0": p0, "p1": p1, "implied": T / p0 - 1,
                     "actual": p1 / p0 - 1, "hit": hit, "up": up, "ended_past": (p1 >= T) if up else (p1 <= T)})
    if len(rows) < 5:
        return {"n": len(rows)}
    df = pd.DataFrame(rows)
    upish = df[df["up"]]
    by_year = []
    for y, g in df.groupby(pd.to_datetime(df["date"]).dt.year):
        by_year.append({"year": int(y), "n": int(len(g)), "implied": float(g["implied"].median()),
                        "actual": float(g["actual"].median()), "hit": float(g["hit"].mean())})
    return {"n": int(len(df)), "firms": int(df["firm"].nunique()), "from": str(df["date"].min()), "to": str(df["date"].max()),
            "hit": float(df["hit"].mean()), "ended_past": float(df["ended_past"].mean()),
            "implied_med": float(df["implied"].median()), "actual_med": float(df["actual"].median()),
            "implied_avg": float(df["implied"].mean()), "actual_avg": float(df["actual"].mean()),
            "share_up": float(df["up"].mean()), "up_hit": float(upish["hit"].mean()) if len(upish) else None,
            "by_year": by_year}


# ----------------------------------------------------------------------------- the company's own forecasts (guidance)
GUIDE = re.compile(r"(?i)\b(sees|guidance|guides|outlook|forecasts?|expects|projects|raises|lifts|boosts|lowers|cuts|"
                   r"reaffirms|reiterates|narrows|withdraws|suspends)\b")
GUIDE_WHAT = re.compile(r"(?i)\b(Q[1-4]|FY ?\d{0,4}|fiscal|full[- ]year|annual|quarter|revenue|sales|EPS|earnings|margin)\b")
GUIDE_ACT = re.compile(r"(?i)\b(raises|lifts|boosts|lowers|cuts|reaffirms|reiterates|narrows|withdraws|suspends|issues|updates|"
                       r"provides|initiates|sets)\b[^.]{0,40}\b(guidance|outlook|forecast)\b")
RESULT = re.compile(r"(?i)(\b(Q[1-4]|quarter)\b.*\b(EPS|sales|revenue)\b)|(\b(EPS|sales|revenue)\b.*\b(beats?|miss(es)?|tops|"
                    r"est\.?|estimates?|consensus)\b)")
RESULT2 = re.compile(r"(?i)\b(reports?|posts?|announces?)\b.*\b(results|earnings)\b")   # "Tesla Reports Q3 2026 Financial Results"
FORWARD = re.compile(r"(?i)\b(aims?|targets?|plans?|expects?|projects?|anticipates?|updates?)\b.*(\b(production|deliver(y|ies)|volumes?|units|capacity|targets)\b|\bby 20\d\d\b)")   # Tesla gives targets, not numeric guidance
NAME_STOP = {"the", "inc", "corp", "corporation", "company", "co", "holdings", "holding", "group", "plc", "ltd", "limited",
             "common", "stock", "class", "shares", "ordinary", "sa", "nv", "ag", "se", "lp", "llc", "and", "of"}
ESTIMATE = re.compile(r"(?i)\bestimates?\b")              # analysts estimate; companies give guidance / outlook / forecasts
COMPANY_WORDS = re.compile(r"(?i)\b(guidance|outlook|forecasts?)\b")
NOT_COMPANY = re.compile(r"(?i)price target|\brating\b|upgrade|downgrade|initiates|coverage|analyst|options|unusual|"
                         r"short interest|insider|whale|\bETF\b|here's|what to expect|preview|earnings scheduled")


def _word(w: str) -> str:
    return re.sub(r"[^a-z0-9]", "", w.lower().replace("\u2019", "'").removesuffix("'s"))


def company_forecasts(items: list[dict], limit: int = 12, firms=(), self_sym: str | None = None,
                      company: str | None = None) -> list[dict]:
    """Headlines where the company states its own forecast, plus its reported results, newest first. Headlines that
    name an analyst firm covering the stock (or a big broker, unless the page is that broker's own stock) are
    analysts' notes, not the company: "Morgan Stanley Raises Tesla Q2 Delivery Estimate" was shown as Tesla's own
    forecast until this check was added on 2026-11-27."""
    from .signals import BROKERS

    pats = [re.escape(f.strip()) for f in firms if f and len(f.strip()) >= 3]
    pats += [p.strip() for s, p in BROKERS.items() if s != self_sym]
    firm_re = re.compile(r"(?i)\b(?:" + "|".join(pats) + r")") if pats else None
    # The company speaks first in its own headlines ("Dell Technologies Raises ...", "Tesla Reports ..."); analysts'
    # notes start with the firm ("Morgan Stanley Raises Tesla ..."), commentary with a person ("Michael Dell Discusses").
    names = {_word(w) for w in re.split(r"[\s,./()-]+", company or "") if _word(w) and _word(w) not in NAME_STOP}
    names |= {_word(self_sym or "")} - {""}
    out = []
    for n in items:
        h = n.get("headline") or ""
        if NOT_COMPANY.search(h) or (firm_re and firm_re.search(h)):
            continue
        if names and _word((h.split() or [""])[0]) not in names:
            continue
        forecast = ((GUIDE.search(h) and GUIDE_WHAT.search(h)) or GUIDE_ACT.search(h) or FORWARD.search(h)) and \
            not (ESTIMATE.search(h) and not COMPANY_WORDS.search(h))
        kind = "forecast" if forecast else "results" if (RESULT.search(h) or RESULT2.search(h)) else None
        if kind:
            out.append({"kind": kind, "headline": h, "url": n.get("url"), "time": n.get("created_at") or n.get("time"),
                        "summary": tidy(re.sub(r"<[^>]+>", " ", n.get("summary") or ""))[:320]})
    out.sort(key=lambda x: x["time"] or "", reverse=True)
    return out[:limit]
