"""Analysts' calls read from headlines (2026-12-22).

Yahoo's list of each firm's upgrades, downgrades and price targets stopped on 2026-11-12, for every stock. The newer
calls are in the headlines this dashboard already gets: who, on which stock, the rating and the target before and after.
read_call() turns one story into the same row as Yahoo's; merge() adds the rows to Yahoo's list without doubles.
Only a story about one firm and one stock is read, and nothing is guessed: what the story doesn't say stays empty."""

from __future__ import annotations

import re
from datetime import date

# A firm as headlines write it -> its name in Yahoo's list, and its own ticker (a bank's call on another company is
# often tagged with the bank as well).
FIRMS = [(r"Morgan Stanley", "Morgan Stanley", "MS"), (r"Citigroup|Citi(?! ?[a-z])", "Citigroup", "C"), (r"Barclays", "Barclays", "BCS"), (r"UBS", "UBS", "UBS"),
         (r"Wells Fargo", "Wells Fargo", "WFC"), (r"BofA|B of A|Bank of America", "B of A Securities", "BAC"), (r"J\.? ?P\.? ?Morgan(?: Chase)?", "JP Morgan", "JPM"),
         (r"Deutsche Bank", "Deutsche Bank", "DB"), (r"Piper Sandler", "Piper Sandler", "PIPR"), (r"Wedbush", "Wedbush", None), (r"Goldman(?: Sachs)?", "Goldman Sachs", "GS"),
         (r"Mizuho", "Mizuho", "MFG"), (r"RBC", "RBC Capital", "RY"), (r"Jefferies", "Jefferies", "JEF"), (r"Stifel", "Stifel", "SF"), (r"Key ?Banc?(?: Capital(?: Markets)?)?", "Keybanc", "KEY"),
         (r"Needham", "Needham", None), (r"BMO", "BMO Capital", "BMO"), (r"Rosenblatt", "Rosenblatt", None), (r"Oppenheimer", "Oppenheimer", "OPY"), (r"Evercore(?: ISI)?", "Evercore ISI Group", "EVR"),
         (r"Truist", "Truist Securities", "TFC"), (r"Cantor(?: Fitzgerald)?", "Cantor Fitzgerald", None), (r"Raymond James", "Raymond James", "RJF"), (r"(?:Robert W\.? )?Baird", "Baird", None),
         (r"D\.? ?A\.? Davidson", "DA Davidson", None), (r"Bernstein", "Bernstein", None), (r"Canaccord(?: Genuity)?", "Canaccord Genuity", None), (r"Citizens(?: JMP| Capital Markets)?|JMP", "Citizens", "CFG"),
         (r"TD Cowen", "TD Cowen", "TD"), (r"TD Securities", "TD Securities", "TD"), (r"Telsey", "Telsey Advisory Group", None), (r"Susquehanna", "Susquehanna", None), (r"Guggenheim", "Guggenheim", None),
         (r"Benchmark", "Benchmark", None), (r"Loop Capital", "Loop Capital", None), (r"Nomura", "Nomura", "NMR"), (r"Argus", "Argus Research", None), (r"Wolfe", "Wolfe Research", None), (r"BTIG", "BTIG", None),
         (r"Tigress", "Tigress Financial", None), (r"Macquarie", "Macquarie", None), (r"HSBC", "HSBC", "HSBC"), (r"B\. ?Riley", "B. Riley Securities", "RILY"), (r"Northland", "Northland Capital Markets", None),
         (r"Roth(?: Capital| MKM)?(?!schild)", "Roth Capital", None), (r"Atlantic Equities", "Atlantic Equities", None), (r"Keefe,? Bruyette(?: (?:&|and) Woods)?|KBW", "Keefe, Bruyette & Woods", None),
         (r"Scotiabank", "Scotiabank", "BNS"), (r"CFRA", "CFRA", None), (r"Monness", "Monness, Crespi, Hardt", None), (r"DZ Bank", "DZ Bank", None), (r"(?:Exane )?BNP Paribas(?: Exane)?", "BNP Paribas", None),
         (r"Daiwa", "Daiwa Capital", None), (r"Melius", "Melius Research", None), (r"Craig[- ]Hallum", "Craig-Hallum", None), (r"Seaport(?: Global| Research)?", "Seaport Global", None),
         (r"Moffett?Nathanson", "MoffettNathanson", None), (r"Capital One(?: Securities)?", "Capital One", "COF"), (r"Autonomous Research", "Autonomous Research", None), (r"JonesTrading", "JonesTrading", None), (r"StoneX", "StoneX", "SNEX"), (r"New Street", "New Street Research", None), (r"Freedom(?: Broker| Capital)", "Freedom Broker", "FRHC"), (r"William Blair", "William Blair", None),
         (r"Stephens", "Stephens & Co.", None), (r"Berenberg", "Berenberg", None), (r"CLSA", "CLSA", None), (r"Soci[eé]t[eé] G[eé]n[eé]rale", "Societe Generale", None), (r"Maxim Group", "Maxim Group", None),
         (r"GLJ", "GLJ Research", None), (r"H\.? ?C\.? Wainwright", "HC Wainwright & Co.", None), (r"Summit Insights", "Summit Insights Group", None), (r"KGI", "KGI Securities", None),
         (r"Gordon Haskett", "Gordon Haskett", None), (r"China Renaissance", "China Renaissance", None), (r"Compass Point", "Compass Point", None), (r"Rothschild(?: (?:&|and) Co\.?)?(?: Redburn)?|Redburn(?: Atlantic)?", "Rothschild & Co", None),
         (r"Erste", "Erste Group", None), (r"CICC", "CICC", None), (r"CIBC", "CIBC", "CM"), (r"Arete", "Arete Research", None), (r"Phillip(?: Securities| Capital)", "Phillip Securities", None),
         (r"GF Securities", "GF Securities", None), (r"Ladenburg", "Ladenburg Thalmann", None), (r"DBS", "DBS Bank", None), (r"Lake Street", "Lake Street", None), (r"Zacks", "Zacks", None), (r"Citic", "Citic Securities", None),
         (r"President Capital", "President Capital", None), (r"Fubon", "Fubon Securities", None), (r"Morningstar", "Morningstar", "MORN"), (r"Leerink", "Leerink Partners", None), (r"Itau", "Itau BBA", "ITUB"),
         (r"Santander", "Santander", "SAN"), (r"Bank of Nova Scotia", "Scotiabank", "BNS"), (r"National Bank", "National Bank", None), (r"Edward Jones", "Edward Jones", None), (r"Haitong", "Haitong", None),
         (r"SMBC Nikko", "SMBC Nikko", None), (r"Vertical Research", "Vertical Research", None), (r"BWS", "BWS Financial", None), (r"LightShed", "LightShed Partners", None), (r"Pivotal", "Pivotal Research", None)]
FIRM = [(re.compile(rf"(?<![\w-])(?:{p})(?!\w)"), name, own) for p, name, own in FIRMS]
SLUG = [(re.compile(rf"(?<!\w)(?:{p})(?!\w)", re.I), name) for p, name, _ in FIRMS]
_RATE = (r"strong[- ]buy|conviction[- ]buy|top[- ]pick|buy|(?:(?:market|sector)[- ])?outperform|overweight|accumulate|positive|(?:market|sector|peer)[- ]perform|(?:sector|market)[- ]weight|equal[- ]?weight|"
         r"in[- ]line|neutral|hold|perform|(?:(?:market|sector)[- ])?underperform|underweight|reduce|negative|strong[- ]sell|sell")
Q = r"[\"'“”‘’]?"
RATE = rf"{Q}\b({_RATE})\b{Q}"
ABOUT = re.compile(r"(?i)\b(?:price targets?|target price|upgrad\w+|downgrad\w+|initiat\w+ (?:coverage|\S+ (?:coverage|at|with))|(?:starts?|begins?|resum\w+|assum\w+) coverage|(?:maintain|reiterat|reaffirm|keep|repeat|affirm)\w* .*\brating)")
MONEY = r"(?<![A-Za-z€£])(?:US)?\$ ?(\d[\d,]*(?:\.\d+)?)"
GAP = r"[^$.;]{0,45}?"
PAIRS = [(re.compile(rf"(?i)\bfrom {GAP}{MONEY}{GAP}\bto {GAP}{MONEY}"), (2, 1)), (re.compile(rf"(?i)\bto {GAP}{MONEY},?{GAP}\bfrom {GAP}{MONEY}"), (1, 2)),
         (re.compile(rf"(?i)\bto {GAP}{MONEY},?{GAP}\b(?:previous|prior|earlier|former)\b{GAP}{MONEY}"), (1, 2))]
ONE = [re.compile(rf"(?i)\btargets?\b[^$;]{{0,70}}?\b(?:to|of|at|is|with)\b {GAP}{MONEY}"), re.compile(rf"(?i){MONEY} (?:price )?target")]
RATES = [(re.compile(rf"(?i)\bfrom (?:an? |its )?{RATE}(?: rating)?(?: to| and set[^.]*? to) (?:an? )?{RATE}"), (2, 1)), (re.compile(rf"(?i)\b(?:to|at) (?:an? )?{RATE}(?: rating)?,? from (?:an? )?{RATE}"), (1, 2))]
RATE1 = [re.compile(rf"(?i)\b(?:to|at|with|an?|its?|the|maintain\w*|reiterat\w*|reaffirm\w*|keeps?) (?:an? |its |the )?{RATE}(?: (?:rating|recommendation|with|on|in|and|,)|[.,;]|$)"), re.compile(rf"(?i){RATE} rating")]
LABEL = {"equal weight": "Equal-Weight", "equalweight": "Equal-Weight", "equal-weight": "Equal-Weight", "in line": "In-Line", "in-line": "In-Line"}


def _num(s: str) -> float | None:
    v = float(s.replace(",", ""))
    return v if v > 0 else None


def _label(s: str) -> str:
    s = s.lower()
    return LABEL.get(s) or s.replace("-", " ").title()


def _slug_num(s: str) -> float | None:
    """1-200 is 1,200; 270-62 is 270.62; 1-557-50 is 1,557.50."""
    g = s.split("-")
    if any(len(x) != 3 for x in g[1:-1]) or (len(g) > 1 and len(g[-1]) not in (1, 2, 3)) or len(g) > 4:
        return None
    return float("".join(g)) if len(g) == 1 or len(g[-1]) == 3 else float("".join(g[:-1]) + "." + g[-1])


def _from_slug(url: str) -> dict:
    """What a link says: firm-adjusts-price-target-on-company-to-278-from-298-keeps-buy-rating-..."""
    last = re.sub(r"-ce7[0-9a-f]+$", "", url.split("?")[0].rstrip("/").split("/")[-1].lower())
    out = {"text": last}
    if (m := re.search(r"-to-(\d+(?:-\d+)*)-from-(\d+(?:-\d+)*)(?=-[a-z]|$)", last)) and "target" in last:
        out.update(target=_slug_num(m[1]), prior=_slug_num(m[2]))
    elif m := re.search(r"target-(?:is|of|at|to)-(\d+(?:-\d+)*)(?=-[a-z]|$)|-(\d+(?:-\d+)*)-price-target", last):
        out["target"] = _slug_num(m[1] or m[2])
    out["firms"] = {name for rx, name in SLUG if (k := rx.search(last.replace("-", " "))) and k.start() < 25}
    return out


def _read(firm: str, parts: list[str], words: str, head: str, slug: dict) -> dict | None:
    """One firm's call from its texts (the most reliable first), the words that say what it did, and what the link says."""
    c = {"firm": firm, "to": None, "from": None, "target": None, "prior": None}
    for p in parts:                                           # the headline first, then the summary, then the text
        for rx, (a, b) in PAIRS:
            if not c["prior"] and (m := rx.search(p)):
                t, was = _num(m[a]), _num(m[b])
                if c["target"] in (None, t):
                    c.update(target=t, prior=was)
        for rx in ONE:
            if not c["target"] and (m := rx.search(p)):
                c["target"] = _num(m[1])
        for rx, (a, b) in RATES:
            if not c["from"] and (m := rx.search(p)):
                c.update(to=_label(m[a]), **{"from": _label(m[b])})
        for rx in RATE1:
            if not c["to"] and (m := rx.search(p)):
                c["to"] = _label(m[1])
    if slug.get("target") and (not slug["firms"] or firm in slug["firms"]):
        if not c["target"] or (c["target"] == slug["target"] and not c["prior"]):
            c.update(target=slug["target"], prior=slug.get("prior"))
    on_target = re.search(r"(?i)\b(?:up|down)grad\w+ (?:[\w.&]+ ){0,5}price target", head)     # "downgrades Intel price target": a lower target
    if not on_target and re.search(r"(?i)\bupgrad(?:e|es|ed|ing)\b", words):
        c["action"] = "Upgrade"
    elif not on_target and re.search(r"(?i)\bdowngrad(?:e|es|ed|ing)\b", words):
        c["action"] = "Downgrade"
    elif re.search(r"(?i)\binitiat\w+|\b(?:starts?|begins?|began|assum\w+|resum\w+) coverage", words):
        c["action"] = "Starts coverage"
    else:
        c["action"] = "Keeps rating" if c["to"] and not c["from"] else "New target" if c["target"] else None
    if c["target"] and c["prior"] and not 1 / 6 < c["target"] / c["prior"] < 6:       # before and after a stock split, or misread
        c["prior"] = None
    if not c["action"] or not (c["target"] or c["to"]):
        return None
    t, was = c["target"], c["prior"]
    c["pt_action"] = None if not t else "Raises" if was and t > was else "Lowers" if was and t < was else "Maintains" if was else "Announces"
    return c


def read_call(story: dict, sym: str) -> dict | None:
    """The call a story reports on `sym`, or None if it isn't one firm's call that can be read safely."""
    head = story.get("headline") or ""
    if not ABOUT.search(head) or re.search(r"(?i)\b(?:multiple|several|wall street|analysts) (?:analysts |firms )?(?:adjust|update|raise|cut|lower)", head) and not story.get("url"):
        return None
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", story.get("content") or ""))[:700]
    body = f"{head}. {story.get('summary') or ''} {text}"
    slug = _from_slug(story.get("url") or "")
    named = [(m.start(), name, own) for rx, name, own in FIRM if (m := rx.search(head)) and own != sym]
    many = len({n for _, n, _ in named}) > 1 or re.search(r"(?i)\banalysts\b|\bbanks\b|\bbrokers\b|\binstitutions\b", head)
    if not named and not many:                                # "Analyst adjusts X price target": the firm is in the text
        rest = f"{story.get('summary') or ''} {text}"
        inside = {(name, own) for rx, name, own in FIRM if rx.search(rest) and own != sym}
        named = [(0, *next(iter(inside)))] if len(inside) == 1 else []
    if many or not named:                                     # a round-up: only its link can name one firm's numbers
        if len(slug["firms"]) != 1 or not slug.get("target"):
            return None
        firm, body = next(iter(slug["firms"])), ""
        if any(own == sym and name == firm for _, name, own in FIRMS):
            return None
    else:
        firm = named[0][1]
    parts = [head + ".", f"{story.get('summary') or ''}", text] if body else []
    words = slug["text"].replace("-", " ") if not body else f"{head}. {story.get('summary') or ''}"
    c = _read(firm, parts, words, head, slug)
    return c and {**c, "url": story.get("url"), "src": "news", "round_up": not body}


def in_todays_shares(c: dict, splits: list) -> dict:
    """A target set before a stock split, divided by the split. `splits`: [day, new shares per old share]."""
    k = 1.0
    for day, ratio in splits:
        k *= ratio if c["date"] < day and ratio > 0 else 1.0
    return c if k == 1.0 else {**c, **{f: round(c[f] / k, 2) if c.get(f) else c.get(f) for f in ("target", "prior")}, "split": True}


def _clauses(text: str, sym: str) -> list[tuple[str, str]]:
    """A round-up cut into (firm, its words): from where a firm is named to where the next one is, within the sentence. A sentence that
    names several firms together ("Rosenblatt and William Blair raised their targets to $260") says too little about each: left out."""
    out = []
    for part in re.split(r"(?<=[a-z\d'\"”’)])[.;]\s+(?=[A-Z])", text):
        at = sorted({m.start(): (m.end(), name, own) for rx, name, own in FIRM for m in rx.finditer(part)}.items())
        keep = []
        for a, (b, name, own) in at:                          # a name inside a longer one (TD in TD Cowen) counts once
            if not keep or a >= keep[-1][1]:
                keep.append((a, b, name, own))
        names = [k for i, k in enumerate(keep) if k[2] not in {q[2] for q in keep[:i]}]
        for i, (a, b, name, own) in enumerate(names):
            words = part[a: names[i + 1][0] if i + 1 < len(names) else len(part)]
            joined = i + 1 < len(names) and re.fullmatch(r"[^$]{0,40}?(?:,| and| &|, and)\s*", part[b: names[i + 1][0]]) and "$" not in words
            follows = i > 0 and "$" not in part[names[i - 1][1]: a] and re.search(r"(?:,| and| &)\s*$", part[names[i - 1][1]: a]) and len(part[names[i - 1][1]: a]) < 45
            if not joined and not follows and own != sym:
                out.append((name, words))
    return out


def read_round_up(story: dict, sym: str) -> list[dict]:
    """The calls in a story about several firms, read clause by clause: "Stifel lowered its target to $1,000 from $1,500. HSBC ..."."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", story.get("content") or story.get("summary") or ""))[:2500]
    out, on_targets = {}, re.search(r"(?i)\bprice targets?\b", story.get("headline") or "")
    for firm, words in _clauses(text, sym):
        if not re.search(r"(?i)\b(?:targets?|rating|upgrad\w+|downgrad\w+|initiat\w+|coverage)\b", words):
            if not (on_targets and any(rx.search(words) for rx, _ in PAIRS)):       # "..., BofA to $746 from $850" in a list of targets
                continue
        # the clause as if it were a story of its own
        c = _read(firm, [words + "."], words, words, {"text": "", "firms": set()})
        if c and firm not in out:
            out[firm] = {**c, "url": story.get("url"), "src": "news"}
    return list(out.values())


def read_calls(story: dict, sym: str) -> list[dict]:
    """Every call on `sym` that a story reports. Yahoo's and Nasdaq's stories ("via") are often articles that repeat an old target:
    they count only when the headline itself says which firm did what."""
    one = read_call(story, sym)
    if story.get("via"):
        head = story.get("headline") or ""
        ok = one and not one.get("round_up") and any(name == one["firm"] and rx.search(head) for rx, name, _ in FIRM)
        return [{k: v for k, v in one.items() if k != "round_up"}] if ok else []
    if not ABOUT.search(story.get("headline") or "") and not re.search(r"(?i)\banalysts?\b.*\b(?:ratings?|targets?)\b", story.get("headline") or ""):
        return []
    more = read_round_up(story, sym) if one is None or one.get("round_up") else []
    calls = {c["firm"]: c for c in more}
    if one and one["firm"] not in calls:
        calls[one["firm"]] = one
    return [{k: v for k, v in c.items() if k != "round_up"} for c in calls.values()]


def _days(a: str, b: str) -> int:
    return abs((date.fromisoformat(a) - date.fromisoformat(b)).days)


def _same(a: dict, b: dict) -> bool:
    """The same call told twice: one firm within 4 days, and nothing in one that contradicts the other."""
    return (a["firm"] == b["firm"] and _days(a["date"], b["date"]) <= 4
            and (not a["target"] or not b["target"] or abs(a["target"] / b["target"] - 1) < .005)
            and not ({a["action"], b["action"]} == {"Upgrade", "Downgrade"}))


def merge(yahoo: list[dict], news: list[dict]) -> list[dict]:
    """Yahoo's calls and those from headlines, newest first, each once. A second story fills what the first left out."""
    out = [dict(c) for c in yahoo]
    for n in sorted(news, key=lambda c: c["date"]):
        old = next((c for c in out if _same(c, n)), None)
        if old is None:
            out.append(dict(n))
        elif old.get("src") == "news":
            for k in ("to", "from", "target", "prior"):
                old[k] = old[k] or n[k]
            if old["action"] in ("New target", "Keeps rating") and n["action"] not in ("New target",):
                old["action"] = n["action"]
            if old["action"] == "Starts coverage" and old["prior"]:      # it had a target before, so this isn't a start
                old["action"] = "Keeps rating"
            if old["target"] and old["prior"]:
                old["pt_action"] = "Raises" if old["target"] > old["prior"] else "Lowers" if old["target"] < old["prior"] else "Maintains"
    return sorted(out, key=lambda c: c["date"], reverse=True)


def firms_now(yahoo: list[dict], calls: list[dict]) -> list[dict]:
    """What each firm says now: its newest target, whether from Yahoo's list or a headline."""
    best = {f["firm"]: f for f in yahoo}
    for c in sorted(calls, key=lambda c: c["date"]):
        old = best.get(c["firm"])
        if c.get("target") and (not old or c["date"] >= old["date"]):
            best[c["firm"]] = {"firm": c["firm"], "date": c["date"], "rating": c.get("to") or (old or {}).get("rating"), "target": c["target"]}
    return sorted(best.values(), key=lambda f: f["date"], reverse=True)[:30]
