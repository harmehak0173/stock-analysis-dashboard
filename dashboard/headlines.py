"""Reads a headline: what it is about (its topic) and whether it is good or bad news for the company.

Until 2026-12-21 this was two word lists, so "Micron Just Tumbled 9% Despite a Record Quarter" read as good news
("record") and "Judge Dismisses Lawsuit Against UnitedHealth" as bad ("lawsuit"). Now each headline is checked for events,
most telling first: an analyst's action, a price move, a court or regulator's decision, results, a change of leadership,
a deal, a contract. What the reader does before looking for them:
  - questions, "could" and "should" are not events ("Could Micron Fall Further?");
  - background is set aside: "despite ...", "after a 14% run", "down 63% from its high", "up 181% this year";
  - quoted remarks are set aside, because a quote often argues the opposite of the news;
  - opinion pieces, stock-picking advice and law-firm adverts are recognised and carry no tone.
When nothing clear happened the tone is 0: no label is better than a wrong one.

With several companies in one headline, `tones` gives each its own reading ("DRI Stock Jumps On Exclusive Uber Eats Deal:
UBER Shares Head For 3-Week Losing Streak" is good for DRI and bad for UBER).
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Callable, NamedTuple

ANALYST, RESULTS, DEAL, LEGAL = "Analyst", "Results / guidance", "Deal", "Probe / legal"
LEADERSHIP, RULES, MOVE = "Leadership", "Rules / approvals", "Price move"
BUSINESS, INSIDERS, OPINION, OTHER = "Business", "Insiders / funds", "Opinion", "Other"
TOPICS = [MOVE, ANALYST, RESULTS, DEAL, BUSINESS, LEGAL, RULES, LEADERSHIP, INSIDERS, OPINION, OTHER]
MINOR = {BUSINESS, INSIDERS, OPINION, OTHER}      # not big news by themselves


class Reading(NamedTuple):
    topic: str
    tone: int          # +1 good news for the company, -1 bad, 0 neither or unclear
    analyst: int       # the same, for an analyst's action only
    ad: bool = False   # a law firm looking for clients


def rx(p: str) -> re.Pattern:
    return re.compile(p, re.I)


GAP = r"(?:[^.;:?!]|(?<=\d)\.(?=\d))"      # anything inside one sentence ("$1.44 billion" is not a sentence end)
RAISE = r"(?:rais(?:e|es|ed|ing)|lift(?:s|ed|ing)?|boost(?:s|ed|ing)?|hik(?:e|es|ed|ing)|increas(?:e|es|ed|ing)|bump(?:s|ed))"
LOWER = r"(?:cut(?:s|ting)?|lower(?:s|ed|ing)?|slash(?:es|ed|ing)?|trim(?:s|med|ming)?|reduc(?:e|es|ed|ing)|chop(?:s|ped)?)"
BROKER = (r"(?:Citi(?:group)?|Goldman(?: Sachs)?|J\.? ?P\.? ?Morgan|Morgan Stanley|BofA|Bank of America|Wells Fargo|UBS|Barclays|"
          r"Deutsche(?: Bank)?|Raymond James|Stifel|Jefferies|Evercore|Piper|Mizuho|TD|RBC|BMO|HSBC|Nomura|Cowen|Oppenheimer|"
          r"Scotiabank|CIBC|KeyBanc|Truist|Cantor|Bernstein|Wedbush|Needham|Rosenblatt|BTIG|Baird|Loop|Susquehanna|Argus|Daiwa|"
          r"Phillip|Arete|Erste|DZ Bank|Seaport|Freedom|Melius|Wolfe|Guggenheim|Benchmark|Canaccord|D\.?A\.? Davidson|Roth|"
          r"Northland|William Blair|Macquarie|CLSA|H\.?C\.? Wainwright|Rothschild|Redburn|Berenberg|BNP|Citic|Tigress|Monness|"
          r"Craig-Hallum|Lake Street|Citizens|Ladenburg|Maxim|MoffettNathanson|New Street|Zacks|Morningstar|CFRA|Capital One|"
          r"Autonomous|B\. ?Riley|HSBC|KGI|President Capital|Fitch|Moody['’]?s)")
GOOD_RATING = r"(?:strong buy|(?<!best )buy|outperform|overweight|accumulate|positive)"
BAD_RATING = r"(?:strong sell|sell|underperform|underweight|reduce)"
MONEY = r"\$\s?([\d,]+(?:\.\d+)?)"

# ---------------------------------------------------------------- what an analyst did
PT_TO_FROM = rx(rf"\btarget\b.*?\bto {MONEY}.*?\bfrom {MONEY}")
PT_FROM_TO = rx(rf"\btarget\b.*?\bfrom {MONEY}.*?\bto {MONEY}")
A_TARGET = r"(?:price targets?\b|target price\b|fair value\b|targets?\b(?= (?:on|to|for|by|at|from|after|as|again|amid|following|ahead|price)\b|[,.;:]|$))"
TARGET_UP = rx(rf"\b{RAISE}\b{GAP}{{0,60}}?\b{A_TARGET}|\btargets?\b(?: \w+){{0,2}} (?:raised|lifted|hiked|boosted|increased)\b")
TARGET_DOWN = rx(rf"\b{LOWER}\b{GAP}{{0,60}}?\b{A_TARGET}|\btargets?\b(?: \w+){{0,2}} (?:cut|lowered|slashed|trimmed|reduced)\b")
DOWNGRADE = rx(r"\bdowngrad(?:e|es|ed|ing)\b")
UPGRADE = rx(r"\bupgrad(?:e|es|ed)\b")
UPGRADE_CONTEXT = rx(rf"\b{BROKER}\b|\b(?:AlphaValue|Nordea|ABG|SEB|Baader|Handelsbanken|Danske|Pareto|Carnegie)\b|\bto (?:an? )?(?:{GOOD_RATING}|neutral|hold|equal|market|sector|in-line)\b|\bratings?\b|\banalysts?\b")
COVERAGE = rx(r"\b(?:initiat\w+|(?:starts?|started|begins?|launch\w*|resum\w+|assum\w+) (?:\w+ ){0,3}coverage|coverage)\b")
RATED_GOOD, RATED_BAD = rx(rf"\b{GOOD_RATING}\b"), rx(rf"\b{BAD_RATING}\b")
ANALYST_TOPIC = rx(r"\bprice targets?\b|\bstock (?:price )?target\b|\bratings?\b|\binitiates? coverage\b|\bcoverage (?:on|of)\b|"
                   rf"\b(?:maintains?|reiterates?|reaffirms?)\b{GAP}{{0,40}}\b(?:{GOOD_RATING}|{BAD_RATING}|neutral|hold)\b|"
                   rf"\banalysts?\b{GAP}{{0,40}}\b(?:targets?|upside|sees?|expects?)\b|\btop (?:chip |stock )?picks?\b|\bstreet-high\b|"
                   rf"\b{BROKER}['’]?s? {GAP}{{0,25}}\btarget\b")

# ---------------------------------------------------------------- the share price moved
LEVEL = r"(?:(?:a|an|new|fresh|another|its|their|all-time|record|multi-year|52-week|\w+-(?:year|month|week)) ){0,4}"      # "a new 52-week" high
WAY = r"(?:trades?|trading|opens?|closes?|closed|heads?|heading|going|goes|moves?|moving|edges?|edged|ticks?|finish(?:es|ed)?)"
UP = rx(r"\b(?:rises|rose(?! parade| bowl)|gains(?!(?: \w+){0,3} (?:approval|access|traction|clearance|attention|support|momentum|ground))|gained|climbs|climbed|climbing|jumps|jumped|jumping|soars|"
        r"soared|soaring|surges|surged|surging|rallies|rallied|rallying|spikes|spiked|rebounds|rebounded|"
        r"rebounding|skyrockets|skyrocketed|skyrocketing|roars|roaring(?! kitty)|leaps|leapt|bounces|"
        rf"{WAY} (?:up|higher)|(?:hits?|nears?) {LEVEL}highs?)\b"
        r"|\b(?:stock|shares|is|are|keeps?) rising\b|\b(?:stock|shares) pop(?:s|ped)\b"
        r"|\b(?:stocks?|shares|futures)(?: all| both| also| mostly)? (?:rise|gain|climb|jump|soar|surge|rally|pop|spike|rebound|move up|up)\b"
        r"|\bleads? [^.;:?!]{0,30}\b(?:rally|gains|gainers|advance)\b"
        r"|, [A-Z]{2,5} (?:and [A-Z]{2,5} )?rally\b|\b(?:climb|jump|soar|surge|rise)$"
        r"|\b(?:adds?|added|gains?|gained) (?:nearly |about |over |almost )?\$[\d.,]+ ?(?:billion|trillion|bn)\b(?! (?:in|of|to) (?:debt|loans?|capex))")
DOWN = rx(r"\b(?:falls(?! short)|fell(?! short)|falling(?! short)|drops|dropped|dropping|slides|slid|sliding|slips|slipped|slipping|slumps|slumped|slumping|sinks|sank|"
          r"sinking|tumbles|tumbled|tumbling|plunges|plunged|plunging|plummets|plummeted|plummeting|declines(?! to\b)|declined(?! to\b)|"
          r"declining|dips|dipped|collapses|collapsed|collapsing|craters|cratered|retreats|retreated|tanked|"
          rf"{WAY} (?:down|lower)|(?:hits?|nears?) {LEVEL}lows?|sells off|sold off|selling off|losing streak|sank the stock)\b"
          r"|\b(?:stocks?|shares|futures)(?: all| both| also| mostly)? (?:fall|drop|slide|slip|slump|sink|tumble|plunge|plummet|decline|dip|collapse|move lower|down)\b"
          r"|\bleads? [^.;:?!]{0,30}\b(?:declines|losers|losses|sell-?off)\b"
          r"|\b(?:drags?|dragged|sends?|sent|pulls?|pulled)\b[^.;:?!]{0,60}\b(?:down|lower)\b"
          r"|\b(?:loses?|lost|sheds?|shed|erases?|erased|wipes? out|wiped out) (?:nearly |about |over |almost )?\$[\d.,]+ ?(?:billion|trillion|bn)\b"
          r"|\b(?:stocks?|shares)\b[^.;:?!]{0,30}\bunder pressure\b")
DROPS_OTHER = rx(r"\bdrop(?:s|ped|ping) (?:an? |the |its |new )*(?:bombshell|lawsuits?|cases?|suits?|charges|plans?|probe|bid|out|off|support|hint)")
UP_PCT = rx(r"\bup (?:about |nearly |over |almost |more than |as much as )?(\d+(?:\.\d+)?)%")
DOWN_PCT = rx(r"\bdown (?:about |nearly |over |almost |more than |as much as )?(\d+(?:\.\d+)?)%")
SENT_UP = rx(r"\b(?:sends?|sent|lifts?|lifted|drives?|drove|fuels?|boosts?)\b[^.;:?!]{0,60}\b(?:soaring|higher|surging|jumping|up)\b"
             r"|\b(?:lifts|lifted|boosts|boosted) [^.;:?!]{0,30}\b(?:stock|shares|alphabet)\b")
LONG_AGO = rx(r"\b(?:this year|in a year|over (?:the|a) (?:past |last )?year|year[- ]to[- ]date|ytd|from (?:its|their|a|the)(?: \w+)? (?:high|peak|record)|"
              r"from its|since|in 20\d\d|off its|in (?:\w+ |the last \w+ |the past \w+ )?(?:months|years|decades?)|by (?:the end of )?20\d\d|"
              r"over (?:the (?:last|past) )?\w+ years|(?:\w+ )?years ago|below its|this decade)\b")
BACKGROUND = rx(r"\b(?:despite|even though|although|even after|following|after|denting|extending|erasing|even with|in spite of|"
                r"ahead of|before|amid)\b[^,.;:—–]*")
MAYBE = rx(r"\b(?:could|may|might|would|will|can|should|if|won['’]t|can['’]t|cannot|whether|how|expects?|predicts?|until|when|needs?|must|"
           r"(?<!continues )(?<!continue )(?<!continued )to|the|a|an|this|that|its|their|any|no|of)\b(?:\W+[\w’'%.-]+){0,2}\W*$|"
           r"\b(?:not|didn['’]t|don['’]t|isn['’]t|aren['’]t)\W*$")
NOUN_BEFORE = rx(r"\b(?:the|a|an|this|that|its|their|any|no|of|for|post-earnings|price)\W*$")
# Prices that are not the share price
NOT_SHARES = rx(r"\b(?:costs?|expenses|cash|layoffs|prices for|used \w+(?: \w+)? prices?|oil|bitcoin|chip prices|memory prices|"
                r"nand prices|dram prices|demand|market share|yields?|inflation|interest rates|tensions|concerns|fears|competition|nose gear)\b(?:\W+\w+){0,2}\W*$")

# ---------------------------------------------------------------- courts and regulators
LAW_FIRM = rx(r"\b(?:LLP|law offices?|law firm|korsinsky|rosen|pomerantz|bragar|kirby mcinerney|monteverde|halper sadeh|faruqi|glancy|"
              r"schall|hagens berman|robbins geller|bernstein liebhard|kessler topaz|kahn swick|labaton|bronstein|gainey|"
              r"holzer|frank r\. cruz|johnson fistel|lead plaintiff|(?:shareholder|investor|class action) (?:alert|reminder|deadline)|"
              r"reminds (?:investors|shareholders)|encourages (?:investors|shareholders))\b")
CLAIM_FORM = rx(r"\b(?:how to claim|claim (?:your|part|cash|up to)|to claim cash|(?:qualify|eligible) for\b[^.]*\bsettlement)\b")
LOST_CASE = rx(rf"\b(?:dismiss\w*|reject\w*|den(?:y|ies|ied)|toss\w*)\b{GAP}{{0,40}}['’]s?\s+(?:[\w-]+ )?(?:challenge|appeal|motion|bid|request|petition|effort)\b|"
               rf"\b(?:den(?:y|ies|ied)|rejects?|rejected)\b{GAP}{{0,40}}\bmotion to dismiss\b|"
               rf"\b(?:loses?|lost)\b{GAP}{{0,40}}\b(?:appeal|case|lawsuit|court|ruling|trial|verdict)\b|"
               r"\b(?:rules?|ruled|ruling) against\b|\bfound (?:liable|guilty)\b|\bupholds?\b[^.;]{0,40}\b(?:fine|penalty)\b")
WON_CASE = rx(rf"\b(?:blocks?|blocked|den(?:y|ies|ied))\b{GAP}{{0,30}}\bclass[- ]action\b|\b(?:wins?|won|prevails?|secures?)\b{GAP}{{0,40}}\b(?:appeal|lawsuit|suit|ruling|verdict|court|dismissal|patent (?:case|fight|dispute))\b|"
              rf"\b(?:dismiss(?:es|ed)?|toss(?:es|ed)?|throws? out|threw out|rejects?|rejected|drop(?:s|ped)?|clos(?:es|ed)|ends?|ended|overturn(?:s|ed)?)\b"
              rf"{GAP}{{0,50}}\b(?:lawsuits?|suits?|charges|claims|probe|investigation|complaint|antitrust case|fine|penalty)\b|"
              r"\bdid not (?:violate|break|infringe)\b|\bcleared of\b|\bno wrongdoing\b|\brul(?:es|ed) (?:in favou?r of|for)\b")
ASKS_COURT = rx(r"\b(?:motion|bid|seeks?|asks?|moves|request|petitions?|wants|urges?)\b(?:\W+\w+){0,4}\W+to (?:dismiss|toss|drop|throw)\b")
SETTLED = rx(r"\bsettl(?:e|es|ed|ing|ement|ements)\b")
SUES = rx(r"^\W*((?:[\w.&'’,-]+\s+){1,7}?)(?:sues?|sued(?! by)|(?:files?|filed) (?:an? )?(?:[\w-]+ ){0,4}(?:lawsuits?|suits?|complaint) (?:against|to|over))\b")
OWN_CASE_LOST = rx(r"\b(?:dismiss\w*|toss\w*|reject\w*)\b(?: \w+ of)? ([\w.& -]{2,40})['’]s? (?:[\w-]+ ){0,3}(?:lawsuit|suit|complaint|case)\b(?: against (.*))?")
SUING_BODY = rx(r"\b(?:states?|attorneys?|ag|doj|ftc|sec|eu|investors?|shareholders?|users?|customers?|city|county|union|workers|employees?|"
                r"parents|regulators?|government|department|authors|publishers|former|class|group|california|texas|new york)\b")
IN_TROUBLE = rx(r"\b(?:probe[sd]?|probing|investigat(?:e|es|ed|ing|ion|ions)|subpoena\w*|lawsuits?|sues|sued|suing|antitrust|(?<!anti-)fraud(?! (?:prevention|detection|protection|deflect|fighting|alerts?))|indict\w*|"
                r"class action|fined|unfair labou?r|whistleblower|smuggl\w+|under (?:\w+ ){0,3}(?:investigation|scrutiny|safety review)|"
                r"accus(?:es|ed|ing)|alleg(?:es|ed|ing|ations?)|(?:hit with|faces?|facing|seeks?|imposes?) [^.;]{0,30}\b(?:fines?|penalty|charges|claims)|"
                r"charged (?:with|by|over)|securities litigation|orders? \w+ to\b)")
LEGAL_TOPIC = rx(r"\b(?:court|judge|jury|lawsuits?|trial begins|legal|attorney general|sentenc\w+|DOJ|FTC|justice department|testif\w+|fines?)\b")

# ---------------------------------------------------------------- approvals, bans, drug trials
OFFICIAL = r"(?:FDA|EMA|EU|EU-wide|European|regulators?|regulatory|agency|cabinet|government|NHTSA|FAA|ministry|Swiss|Commission|Congress|state)"
APPROVED = rx(rf"\b{OFFICIAL}\b{GAP}{{0,40}}\b(?:approv(?:es|ed|al)|clears|cleared|clearance|authoriz(?:es|ed|ation)|greenlights?|green light)\b|"
              rf"\b(?:receives?|received|wins?|won|gets?|got|secures?|secured|gains?|granted|obtains?)\b{GAP}{{0,50}}\b(?:approval|clearance|authorization|green light|go-ahead)\b|"
              rf"\beas(?:e|es|ing)\b{GAP}{{0,40}}\b(?:restrictions?|curbs?|controls?|tariffs?)\b|"
              rf"\b(?:positive|successful)\b{GAP}{{0,40}}\b(?:phase|trial|topline)\b|\bmeets? (?:its |the )?(?:primary |main )?endpoints?\b")
REFUSED = rx(rf"\brecall(?:s|ed|ing)?\b(?! (?:election|vote))|"
             rf"\b(?:halts?|halted|suspends?|suspended|pauses?|paused|idles?|idled|stops?|stopped)\b{GAP}{{0,40}}\b(?:production|shipments?|sales|service|deliver(?:y|ies)|operations|trial|construction|plants?|orders?|testing)\b|"
             rf"\b(?:rejects?|rejected|refuses? to approve|declines? to approve|declined to approve)\b{GAP}{{0,40}}\b(?:drug|application|treatment|therapy|approval)\b|"
             r"\bcomplete response letter\b|\bclinical hold\b|\bdelist(?:ed|ing|s)?\b|\b(?:banned|barred|blocked) (?:from|in|by)\b|"
             rf"\b(?:trial|study|drug)\b{GAP}{{0,30}}\b(?:fails?|failed|misses|missed)\b|\bfail(?:s|ed)\b{GAP}{{0,30}}\b(?:trial|study|endpoint)\b")
NOT_YET = rx(r"\b(?:could|may|might|would|will|should|if|to|seeks?|awaits?|awaiting|pending|hopes?|faces?|hurdles?|delays?|nears?|expects?|for)\b(?:\W+\w+){0,3}\W*$")
NOT_MET = rx(r"\b(?:not|n['’]t|fails? to) meet\b")
RULES_TOPIC = rx(r"\b(?:tariffs?|export (?:controls?|curbs?|rules?|restrictions?|ban)|FDA|regulator[sy]?|regulations?|approv\w+|sanctions?|recall\w*|ban|bans|banned|"
                 r"curbs|clearance|phase [123]|clinical|commerce (?:secretary|chief|department)|compliance)\b")

# ---------------------------------------------------------------- results and guidance
MONEY_WORD = r"(?:estimates?|expectations?|forecasts?|consensus|earnings|revenue|profits?|sales)"
BEAT = rx(rf"\b(?:beats?|beating|tops?|topped|exceeds?|exceeded|surpass(?:es|ed)?|crush(?:es|ed)|smash(?:es|ed))\b{GAP}{{0,45}}\b{MONEY_WORD}\b|"
          rf"\b(?:earnings|revenue|profit|sales|EPS|Q[1-4]|quarter) (?:\w+ )?beats?\b|"
          rf"\b(?:{RAISE}|upgrades?|upgraded)\b{GAP}{{0,40}}\b(?:guidance|outlook|forecast|dividend)\b|"
          rf"\brecord (?:[\w-]+ ){{0,4}}(?:quarter|revenue|results|profits?|sales|earnings|deliveries|bookings|orders)\b|"
          rf"\b(?:strong|robust|blowout|stellar|better-than-expected|upbeat)\b{GAP}{{0,30}}\b(?:quarter|results|earnings|revenue|guidance|outlook|sales|demand)\b|"
          r"\bset to (?:beat|exceed|top)\b|\b(?:swings|returns) to (?:a )?profit\b")
MISSED = rx(rf"\b(?:miss(?:es|ed)?|falls? short of|fell short of|trails|lags)\b{GAP}{{0,45}}\b{MONEY_WORD}\b|"
            rf"\b(?:earnings|revenue|profit|sales|EPS|Q[1-4]) miss\b|"
            rf"\b(?:{LOWER}|withdraws?|suspends?)\b{GAP}{{0,40}}\b(?:guidance|outlook|forecast|dividend)\b|"
            rf"\b(?:weak|weaker|soft|softer|disappointing|lackluster|gloomy|downbeat|worse-than-expected|sluggish)\b{GAP}{{0,30}}\b(?:quarter|results|earnings|revenue|guidance|outlook|forecast|sales|demand)\b|"
            rf"\b(?:profit|sales|revenue|earnings|demand|guidance) warning\b|"
            rf"\bwarns? (?:of|on|about|that)\b{GAP}{{0,30}}\b(?:profit|sales|revenue|earnings|demand|margins?|slowdown)\b|"
            rf"\bflags? {GAP}{{0,20}}\b(?:weak\w*|soft\w*|slow\w*)\b|\bswings to (?:a )?loss\b")
RESULTS_TOPIC = rx(rf"\b(?:reports?|announces?|releases?|posts?|reaffirms?)\b{GAP}{{0,60}}\b(?:results|earnings|guidance|quarter)\b|\bguidance\b|"
                   r"\bearnings (?:call|date|report|preview|growth|jump|estimates?)\b|\b(?:revenue|financial|sales) (?:outlook|forecast)\b|\bquarterly\b|\breports? q[1-4]\b|\b(?:revenue|sales|profit) growth\b")

# ---------------------------------------------------------------- people, owners, deals, contracts
TITLE = (r"(?:CEO|CFO|COO|CTO|chief(?: \w+){1,3}|chair(?:man|woman|person)?|president|directors?|executives?|manager|co-founder|"
         r"founder|general counsel)")
CHANGE = (r"(?:resign\w*|steps? down|stepping down|step down|retir(?:e|es|ing|ement)|depart(?:s|ure|ing)|ousted|ouster|fired|leaves|leaving|"
          r"replac(?:e|es|ed|ing)|appoint\w*|names|named|hires?|hired|joins|reinstat\w*|returns as|promot(?:es|ed|ion)|successor|"
          r"succeeds?|succession)")
LEADER_CHANGE = rx(rf"\b{TITLE}\b{GAP}{{0,50}}\b{CHANGE}\b|\b{CHANGE}\b{GAP}{{0,50}}\b{TITLE}\b")
LEADER_OUT = rx(r"\b(?:resign\w*|ousted|ouster|fired|abrupt\w*|steps? down|stepping down)\b")
TOP_JOB = rx(r"\b(?:CEO|CFO|COO|chief|chairman|chair)\b")
TRADED = r"(?:sells?|sold|selling|buys?|bought|buying|acquires?|purchase[sd]?|unloads?|dumps?|dumping|offloads?|exits?|exited|adds?|trims?|cuts?|loads? up|re-shorts|shorts)"
FAMOUS = (r"(?:cathie wood(?:['’]s)?|ark(?: invest)?|(?:michael )?burry|buffett|berkshire|druckenmiller|tepper|third point|loeb|ackman|pershing|"
          r"soros|bridgewater|hedge funds?|activist investors?|peter thiel|dan niles|billionaire)")
OWNERS = rx(rf"\b(?:insiders?|directors?|officer|chair(?:man)?|president|executive|EVP|SVP)\b{GAP}{{0,60}}\b{TRADED}\b{GAP}{{0,40}}\b(?:shares?|stock|stake)\b|"
            rf"\bnotice of proposed (?:share |stock )?sale\b|\binsiders?\b{GAP}{{0,40}}\b(?:transactions?|sold|sells|sale|selling|buying)\b|"
            rf"\b{FAMOUS}\b{GAP}{{0,70}}\b(?:{TRADED}|stakes?|holding|position)\b|\bexits? (?:entire )?stake\b")
BUYBACK = rx(rf"\b(?:announces?|authoriz\w+|approv\w+|launch\w*|unveils?|expands?)\b{GAP}{{0,80}}\b(?:buyback|repurchase)\b")
OFFERING = rx(rf"\b(?:announces?|prices|launch\w*|files|plans|proposes)\b{GAP}{{0,50}}\b(?:(?<!preferred )(?:stock|share|equity|secondary|common) (?:offering|sale)|convertible)\b")
TARGET_OF = rx(rf"\bto be (?:acquired|bought|taken private)\b|\b(?:receives?|gets?)\b{GAP}{{0,20}}\b(?:takeover|buyout|acquisition) (?:offer|bid)\b")
DEAL_TOPIC = rx(r"\b(?:acqui(?:re|res|red|ring|sition|sitions)|mergers?|merging|merge|takeover|buyout|spin-?off|divest\w*|joint venture|"
                r"(?:agrees|offers?|plans|bids?|talks|deal|set) to buy|(?:takes?|buys?|opens?|sells?) (?:an? )?(?:\w+ )?stake|funding round)\b")
WON_WORK = rx(rf"\b(?:wins?|won|awarded|lands?|landed|secures?|secured|clinch\w*|bags)\b{GAP}{{0,60}}\b(?:contracts?|orders?|grants?|deals?|agreement|funding|as (?:a )?customer|task order)\b|"
              rf"\b(?:signs?|signed|inks?|inked)\b{GAP}{{0,40}}\b(?:billion|multi-?billion)\b|"
              rf"\b(?:increases?|grows?)\b{GAP}{{0,25}}\bmarket share\b")
SETBACK = rx(rf"\b(?:delays|delayed|delay in|postpones?|postponed)\b|\b(?:facing|faces?|hit by|due to)\b{GAP}{{0,20}}\bshortages?\b|\b(?:outages?|data breach|hacked|cyberattack|layoffs?|lays off|job cuts|walkout|strikes?)\b|"
             rf"\b(?:raises|raised|faces?|facing|sparks?)\b{GAP}{{0,20}}\b(?:concerns?|questions|backlash|criticism)\b|"
             rf"\bcrash(?:es|ed)?\b|\bcollision\b|\b(?:cancels?|cancell?ed|scraps?|scrapped|terminates?|terminated?)\b{GAP}{{0,30}}\b(?:contracts?|deal|plans?|project|orders?|partnership|agreement)\b|"
             r"\bbankruptcy\b|\bdefaults? on\b|\bgoing concern\b")
BUSINESS_TOPIC = rx(r"\b(?:launch\w*|unveil\w*|introduc\w*|releas\w*|partner\w*|collaborat\w*|integrat\w*|contracts?|expand\w*|expansion|opens?|open|"
                    r"signs?|signed|agreements?|deploy\w*|rolls? out|rolling out|plants?|factory|facility|products?|invests?|investment|data cent(?:er|re)s?|"
                    r"platform|app|apps|suppl(?:y|ies)|shipping|store|update|updates|upgrade|features?|pilot|installs?|service|services|teams? up|"
                    r"tools?|develop\w*|enlists|connects|marketplace|adds|supports?|building|builds)\b")

# ---------------------------------------------------------------- opinion and advice
ADVICE = rx(r"^(?:opinion|prediction|bold claim|analysis|social buzz)\b|\bshould (?:you|i|we|investors?|shareholders?)\b|\btime to (?:buy|sell|rotate|take)\b|"
            r"\bbetter (?:buy|stock|pick|bet|ai)\b|\b(?:safer|smarter) (?:bet|buy|stock)\b|\bbuy (?:now|the dip|before|or)\b|\bvs\.? |\bversus\b|\bwhich\b[^.]*\?|"
            r"\$[\d,]+ (?:invested|a month|in [A-Z])|\bif you(?:['’]d| had)? (?:bought|invested)\b|\bhere['’]?(?:s| is| are)\b|\bwhat (?:it|that|this|must|does|investors)\b|"
            r"\bhow (?:to (?:play|buy|invest|trade)|high|many|much)\b|\breasons? (?:to|why)\b|\bthings? (?:to|investors)\b|\bstocks? (?:to|billionaire)\b|"
            r"\b(?:undervalued|overvalued|fair value|fully priced|bull case|bear case|who['’]s right|worth (?:about|by|buying)|takeaways|catalysts?|"
            r"thesis|bulls|bears|valuation)\b|\b(?:by|in|for|into) 20(?:2[7-9]|3\d)\b|\bcould\b|\bmight\b|\bmay\b|\bprobably\b|\blooks? (?:\w+ )?(?:like|cheap|"
            r"expensive|temporary|early|undervalued|overvalued)\b|\bjust (?:told|gave|made)\b|\bwall street (?:sees|isn)\b|\bit['’]s not\b|"
            r"\binvestors (?:need|don|doubt|fear|cannot|can)\b|\bwhy\b")
SPEAKER = rx(r"\b(?:says|said|per|warns|according to|argues|thinks|believes|predicts|calls|touts|flags|sees|names|sticks to)\b")
QUOTE = re.compile(r"“[^”]*”|\"[^\"]{8,}\"|‘[^‘]{8,}?[’](?=[\s,.:;?!)]|$)|(?:(?<=\s)|^)'[^']{12,}'(?=[\s,.:;?!)]|$)")
WHY = rx(r"^\W*(?:why|what (?:moved|happened|sent))\b")
MARKET_WRAP = rx(r"^\W*(?:stock market (?:today|midday)|(?:u\.?s\.? )?futures|wall st(?:reet)?\b)")


def sentences(h: str) -> list[str]:
    parts = re.split(r"(?<=[.?!;])\s+(?=[\"“‘'A-Z0-9])|\s+[—–]\s+|(?<=:)\s+(?=[^:]*\?$)", h)
    out = []
    for p in parts:        # "U.S. chip stocks", "Dr. Reddy's", "vs. Dell", "Dec. 18" are not sentence ends
        if out and re.search(r"(?:\b(?:U\.S|Inc|Corp|Co|Ltd|St|Dr|Mr|Ms|vs|No|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec|J\.P|B|D\.A|H\.C)\.)$", out[-1], re.I):
            out[-1] += " " + p
        elif p.strip():
            out.append(p.strip())
    return out


def _move(s: str) -> tuple[int, int]:
    """(+1/-1/0, position) of the first clear move of the share price in one sentence."""
    best = (0, 10 ** 6)
    for sign, pats in ((1, (UP, SENT_UP, UP_PCT)), (-1, (DOWN, DOWN_PCT))):
        for p in pats:
            for m in p.finditer(s):
                before, rest = s[:m.start()], s[m.end():]
                word = m.group(0).lower()
                if MAYBE.search(before) and not re.search(r"\b(?:stocks?|shares|is|are|was|were|has|have|just|still|down|up)\W*$", before, re.I):
                    continue
                if NOUN_BEFORE.search(before) or NOT_SHARES.search(before) or (word.startswith("drop") and DROPS_OTHER.match(s[m.start():])):
                    continue
                if LONG_AGO.match(rest.lstrip(" ,")) or LONG_AGO.search(re.split(r"[,.;:]| as | on | and ", rest)[0]):
                    continue
                if word.startswith("rall") and re.match(r"\W*(?:for|against|outside|around|behind)\b", rest, re.I):
                    continue
                if p in (UP_PCT, DOWN_PCT) and float(m.group(1)) > 60:      # "up 181%": a long stretch, not news
                    continue
                if m.start() < best[1]:
                    best = (sign, m.start())
                break
    return best


def price_move(text: str) -> int:
    """Whether the headline reports the share price moving: +1, -1, or 0 for no move or both ways."""
    found = []
    for s in sentences(text):
        if s.endswith("?") and not WHY.search(s):
            continue
        if re.search(r"\bvs\.? |\bversus\b", s, re.I):         # a comparison, not a day's news
            continue
        main = re.sub(r"\s+", " ", BACKGROUND.sub(" ", s)).strip()
        sign, _ = _move(main if len(main.split()) >= 2 else s)
        if sign:
            found.append(sign)
    return found[0] if found and len(set(found)) == 1 else 0 if not found else found[0]


FORECASTER = rx(rf"^\W*{BROKER}\b{GAP}{{0,30}}\b(?:({RAISE})|({LOWER})|revis\w+|updates?)\b{GAP}{{0,60}}\b(?:forecasts?|outlook|estimates?)\b")
SPENDING = rx(r"\b(?:capital expenditures?|capex|spending|expenses?)\b")


def _target(h: str) -> int:
    """An analyst's action on the stock: +1, -1 or 0."""
    for p, new_first in ((PT_TO_FROM, True), (PT_FROM_TO, False)):
        m = p.search(h)
        if m:
            try:
                a, b = (float(x.replace(",", "").rstrip(".")) for x in m.groups())
            except ValueError:
                continue
            new, old = (a, b) if new_first else (b, a)
            return (new > old) - (new < old)
    down, up = bool(DOWNGRADE.search(h)), bool(UPGRADE.search(h) and UPGRADE_CONTEXT.search(h) and re.search(r"\bupgrad(?:es|ed)\b|\bupgrade to\b", h, re.I))
    if down != up:
        return 1 if up else -1
    if BEAT.search(h) and not re.search(rf"\b{BROKER}\b", h, re.I):          # "Upgrades Profit Outlook" is the company's own
        return 0
    down, up = bool(TARGET_DOWN.search(h)), bool(TARGET_UP.search(h))
    if down != up:
        return 1 if up else -1
    if COVERAGE.search(h) and not re.search(r"\b(?:neutral|hold|equal[- ]weight|market perform|sector perform)\b", h, re.I):
        good, bad = bool(RATED_GOOD.search(h)), bool(RATED_BAD.search(h))
        if good != bad:
            return 1 if good else -1
    return 0


@lru_cache(maxsize=30000)
def read(headline: str) -> Reading:
    h = re.sub(r"\s+", " ", headline or "").strip()
    if not h:
        return Reading(OTHER, 0, 0)
    if LAW_FIRM.search(h):
        return Reading(LEGAL, 0, 0, ad=True)
    if CLAIM_FORM.search(h):
        return Reading(LEGAL, 0, 0)
    plain = re.sub(r"\s+", " ", QUOTE.sub(" ", h)).strip()          # without quoted remarks
    if len(plain.split()) < 3:
        plain = h
    said = " ".join(s for s in sentences(plain) if not s.endswith("?") or WHY.search(s))      # without questions
    asks, comment = len(said) < len(plain), bool(ADVICE.search(h) or (SPEAKER.search(plain) and QUOTE.search(h)))

    a, move = _target(said), price_move(plain)
    if a:
        if move and move != a and not DOWNGRADE.search(said):
            return Reading(MOVE, move, 0)
        return Reading(ANALYST, a, a)
    if move:
        return Reading(MOVE, move, 0)
    f = FORECASTER.search(said)
    if f and not RESULTS_TOPIC.search(said[:f.start(0) + 1]):
        t = (1 if f.group(1) else -1 if f.group(2) else 0) if re.search(r"\b(?:earnings|EPS|revenue|profit)\b.*\bfor\b|\bestimates? (?:on|for)\b", said, re.I) else 0
        return Reading(ANALYST, t, t)
    if ANALYST_TOPIC.search(plain):
        return Reading(ANALYST, 0, 0)

    if LOST_CASE.search(said):
        return Reading(LEGAL, -1, 0)
    if ASKS_COURT.search(said):                                     # asked for, not decided
        return Reading(LEGAL, 0, 0)
    if WON_CASE.search(said):
        return Reading(LEGAL, 1, 0)
    if SETTLED.search(said) and not comment:
        return Reading(LEGAL, 0, 0)
    if not comment:
        if NOT_MET.search(said) and re.search(r"\bendpoints?\b", said, re.I):
            return Reading(RULES, -1, 0)
        for p, t in ((APPROVED, 1), (REFUSED, -1)):
            m = p.search(said)
            if m:
                waiting = NOT_YET.search(said[:m.start()][-30:]) or (t > 0 and NOT_YET.search(m.group(0)[:-len(m.group(0).split()[-1])]))
                sold_there = re.search(r"\brecall", m.group(0), re.I) and re.search(r"\bsold (?:at|on|in|by|exclusively)\b", said, re.I)
                return Reading(RULES, 0 if waiting or sold_there else t, 0)
    if IN_TROUBLE.search(said):
        m = SUES.search(said)
        ours = bool(m and not SUING_BODY.search(m.group(1)))          # the company is the one suing
        return Reading(LEGAL, 0 if ours or MAYBE.search(said[:IN_TROUBLE.search(said).start()][-25:]) else -1, 0)
    if not comment:
        good, bad = bool(BEAT.search(said)), bool(MISSED.search(said))
        if good != bad and SPENDING.search(said):
            return Reading(RESULTS, 0, 0)
        if good != bad:
            return Reading(RESULTS, 1 if good else -1, 0)
        if LEADER_CHANGE.search(said):
            out = LEADER_OUT.search(said) and TOP_JOB.search(said) and not re.search(r"\bfrom\b.*\bboard\b", said, re.I)
            return Reading(LEADERSHIP, -1 if out else 0, 0)
    if OWNERS.search(plain):
        return Reading(INSIDERS, 0, 0)
    if not comment:
        if TARGET_OF.search(said):
            return Reading(DEAL, 1, 0)
        if BUYBACK.search(said) and not re.search(r"\btransactions?\b", said, re.I):      # not the routine weekly report
            return Reading(BUSINESS, 1, 0)
        if OFFERING.search(said):
            return Reading(BUSINESS, -1, 0)
        if WON_WORK.search(said):
            return Reading(BUSINESS, 1, 0)
        if SETBACK.search(said):
            return Reading(BUSINESS, 0 if re.search(r"\b(?:restores?|resolves?|resolved|fixe[sd]|averts?|averted|withdraws?|avoids?)\b", said, re.I) else -1, 0)
        if RESULTS_TOPIC.search(said):
            return Reading(RESULTS, 0, 0)
    if DEAL_TOPIC.search(plain) and not (comment and asks):
        return Reading(DEAL, 0, 0)
    if comment or asks or MARKET_WRAP.search(plain):
        return Reading(OPINION, 0, 0)
    for topic, p in ((LEGAL, LEGAL_TOPIC), (RULES, RULES_TOPIC), (BUSINESS, BUSINESS_TOPIC)):
        if p.search(plain):
            return Reading(topic, 0, 0)
    return Reading(OPINION if SPEAKER.search(plain) else OTHER, 0, 0)


CAUSES = rx(r"^(?:sends?|sent|lifts?|lifted|drives?|drove|fuels?|boosts?|boosted|drags?|dragged|pulls?|pulled)$")
CLAUSE = re.compile(r"(?:,\s+(?:but|while|and)\s+|\s+(?:as|while|but)\s+|[,;:]\s+|\s+[—–]\s+)")


def tones(headline: str, syms: list[str], names_it: Callable[[str, str], bool]) -> dict[str, int]:
    """Each company's own tone in a headline that names several: from the part of the sentence that names it. A part that
    names nobody is about the company named first."""
    whole = read(headline)
    m = SUES.search(headline) if whole.topic == LEGAL and not whole.ad else None
    if m and not SUING_BODY.search(m.group(1)):          # the one who sues is not in trouble; the one sued is
        return {x: 0 if names_it(m.group(1), x) else -1 if names_it(headline[m.end():], x) else 0 for x in syms}
    m = OWN_CASE_LOST.search(headline) if whole.topic == LEGAL else None
    if m and any(names_it(m.group(1), x) for x in syms):      # the company's own lawsuit was thrown out
        return {x: -1 if names_it(m.group(1), x) else 1 if m.group(2) and names_it(m.group(2), x) else 0 for x in syms}
    if not whole.tone or len(syms) < 2:
        return {}
    first = min(((_first(headline, s, names_it), s) for s in syms), default=(0, syms[0]))[1]
    out: dict[str, int] = {}
    for s in sentences(headline):
        if s.endswith("?") and not WHY.search(s):
            continue
        listed: list[str] = []                    # "Nvidia, AMD and Dell Lead ...": names before the verb arrives
        for part in CLAUSE.split(s):
            r, named = read(part), [x for x in syms if names_it(part, x)]
            if not r.tone or len(part.split()) < 2:
                listed = listed + named if named and len(part.split()) <= 3 else []
                continue
            if r.topic == MOVE and len(named) > 1:          # who moved: named before the verb, or after "sent ... up"
                _, at = _move(part)
                word = part[at:].split(" ")[0].lower() if at < len(part) else ""
                side = part[at:] if CAUSES.match(word) else part[:at]
                named = [x for x in named if names_it(side, x)] or named
            for x in listed + named or [first]:
                out.setdefault(x, r.tone)
            listed = []
    if not out:                                   # the tone needs the whole sentence: it holds for everyone named
        return {}
    return {x: out.get(x, 0) for x in syms}


def _first(headline: str, sym: str, names_it: Callable[[str, str], bool]) -> int:
    """How many words of the headline it takes until the company has been named (large if never)."""
    words = headline.split()
    for i in range(1, len(words) + 1):
        if names_it(" ".join(words[:i]), sym):
            return i
    return 10 ** 6
