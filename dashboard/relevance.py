"""Which stocks a headline is about (2026-12-06).

News sources tag stories loosely. Yahoo attaches every ticker an article mentions ("2 Healthcare Stocks That Keep Raising
Guidance" came tagged PFE and NVDA), and a Canadian release's TSX ticker can be a different US company (Sherritt is S
on the TSX; S in the US is SentinelOne). So a tagged stock keeps a story only if the headline names it:
  - its ticker in capitals ("NVDA Stock Alert"), unless the ticker is a single letter or an everyday word ("AI", "NOW");
  - its company name: the first two words ("Home Depot", "D-Wave", "Bank of America"), the first word alone when it is
    distinctive ("Nvidia", "Pfizer"; not "General" in General Motors or "Texas" in Texas Instruments), or the one word
    of a one-word name ("Target", "Visa");
  - one of its best-known brands or people (ALIASES: "Google" for Alphabet, "iPhone" for Apple).
Only tags a source gave are checked, nothing is added. Funds, coins and index tags are kept as tagged: their news rarely
names them.
"""

from __future__ import annotations

import re

SUFFIX = re.compile(
    r"\b(inc|incorporated|corp|corporation|co|company|companies|ltd|limited|plc|holdings?|group|class [a-c]|"
    r"common stock|ordinary shares?|american depositary shares?|depositary shares?|ads|adr|sa|nv|ag|se|lp|llc|"
    r"the|n v|s a|ab|asa|oyj|spa|units?|warrants?|rights?|series [a-z0-9]+)\b")
STOP = {"of", "and", "for", "the", "de", "la", "le", "del"}
# First words that start many company names: for these only the two-word name counts.
COMMON = {
    "american", "first", "united", "general", "national", "global", "international", "bank", "royal", "home", "texas",
    "western", "eastern", "super", "advanced", "applied", "digital", "energy", "capital", "financial", "health", "golden",
    "great", "north", "south", "west", "east", "pacific", "atlantic", "china", "taiwan", "new", "power", "data", "cloud",
    "solar", "gold", "silver", "oil", "gas", "water", "blue", "green", "red", "black", "white", "star", "sun", "park",
    "city", "life", "care", "smart", "open", "alpha", "core", "main", "one", "prime", "standard", "federal", "state",
    "street", "media", "world", "universal", "allied", "public", "southern", "regional", "consolidated", "marathon",
    "best", "dollar", "analog", "quantum", "micro", "ultra", "rocket", "delta", "jet", "air", "motor", "steel", "realty",
    "trust", "insight", "intuitive", "summit", "apex", "titan", "liberty", "pioneer", "frontier", "select", "edge",
    "check", "wave", "market", "markets", "kinder", "phillips", "duke", "southwest", "carnival", "paramount", "fox",
}
# Tickers that are also everyday capitalised words in headlines ("AI", "ON", "NOW", "ALL").
TICKER_WORDS = {
    "A", "AI", "ALL", "AN", "ANY", "ARE", "AS", "AT", "BE", "BIG", "BY", "CAN", "CAR", "CEO", "CFO", "EV", "FOR", "FUN", "GO",
    "GOOD", "HAS", "HOPE", "IT", "KEY", "LIFE", "LOVE", "LOW", "MAIN", "MAN", "NEW", "NICE", "NOW", "ON", "ONE", "OPEN", "OR",
    "OUT", "PLAY", "REAL", "SAFE", "SEE", "SO", "TRUE", "TV", "UK", "US", "USA", "VERY", "WELL", "WIN", "WORK", "YOU", "IPO",
    "ETF", "GDP", "CPI", "FED", "SEC", "FDA", "DOJ", "FTC", "EU", "AM", "PM", "TOP", "HOT", "NEXT", "PEAK", "RUN",
}
ALIASES = {
    "AAPL": ["iPhone", "iPad", "MacBook", "App Store", "Tim Cook"],
    "GOOGL": ["Google", "YouTube", "Waymo", "Android", "Sundar Pichai"],
    "GOOG": ["Google", "YouTube", "Waymo", "Android", "Sundar Pichai"],
    "META": ["Facebook", "Instagram", "WhatsApp", "Zuckerberg"],
    "AMZN": ["AWS", "Amazon Web Services", "Prime Video", "Andy Jassy"],
    "MSFT": ["Azure", "Xbox", "LinkedIn", "Satya Nadella", "Copilot", "Windows"],
    "NVDA": ["Jensen Huang", "GeForce", "Blackwell", "CUDA"],
    "TSLA": ["Cybertruck", "Robotaxi", "Gigafactory", "Model Y", "Model 3", "Optimus"],
    "BRK.B": ["Berkshire", "Buffett", "Greg Abel"], "BRK.A": ["Berkshire", "Buffett", "Greg Abel"],
    "JPM": ["JPMorgan", "J.P. Morgan", "JP Morgan", "Jamie Dimon"], "C": ["Citi", "Citigroup", "Citibank"], "BAC": ["BofA"],
    "LLY": ["Lilly", "Zepbound", "Mounjaro"], "NVO": ["Wegovy", "Ozempic"],
    "JNJ": ["J&J"], "PG": ["P&G"], "KO": ["Coke"], "PEP": ["Pepsi"],
    "DIS": ["Disney", "Disneyland", "Disney World", "ESPN", "Pixar", "Hulu", "Marvel Studios", "Lucasfilm"],
    "CCL": ["Princess Cruises", "Holland America", "Seabourn", "Costa Cruises"],
    "MSTR": ["MicroStrategy", "Saylor"], "UNH": ["Optum"], "XOM": ["ExxonMobil"], "TSM": ["TSMC"],
    "SMCI": ["Supermicro"], "BKNG": ["Booking.com"], "SNAP": ["Snapchat"], "ZM": ["Zoom"], "BLK": ["BlackRock"],
    "CMG": ["Chipotle"], "WBD": ["Warner Bros", "HBO"], "CMCSA": ["Comcast", "NBCUniversal"], "MAR": ["Marriott"],
}


def norm(s: str) -> str:
    """Lower case, punctuation as spaces, single spaces, padded: " home depot s q3 sales "."""
    return " " + " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split()) + " "


class Names:
    """Built once from {symbol: company name}; tells which of a story's tags its headline names."""

    def __init__(self, names: dict[str, str]):
        self.keys: dict[str, tuple[list[str], list[str]]] = {}      # symbol -> (whole-word phrases, word starts)
        for sym, name in names.items():
            words = norm(SUFFIX.sub(" ", norm(name or ""))).split()
            whole, starts = [], []
            first = words[0] if words else ""
            if len(words) >= 2:
                n = 3 if words[1] in STOP and len(words) >= 3 else 2     # "bank of america", not "bank of"
                whole.append(" ".join(words[:n]))
                if first not in COMMON and len(first) >= 4:
                    (starts if len(first) >= 6 else whole).append(first)
            elif len(first) >= 3:                                     # a one-word name: "Target", "Visa", "Nvidia"
                (starts if len(first) >= 6 else whole).append(first)  # 6+ letters may run on: "unitedhealthcare"
            whole += [norm(a).strip() for a in ALIASES.get(sym, [])]
            self.keys[sym] = (whole, starts)

    def names_it(self, headline: str, sym: str, h: str | None = None) -> bool:
        if len(sym) >= 2 and sym not in TICKER_WORDS and re.search(rf"(?<![A-Za-z0-9.]){re.escape(sym)}(?![A-Za-z0-9])", headline):
            return True
        h = h or norm(headline)
        whole, starts = self.keys.get(sym, ([], []))
        return any(f" {k} " in h for k in whole) or any(f" {k}" in h for k in starts)

    def keep(self, headline: str, syms: list[str], exempt=lambda s: False) -> list[str]:
        """The tags this headline is about; `exempt` tags (funds, coins, indexes) are kept as they are."""
        h = norm(headline)
        return [s for s in syms if exempt(s) or self.names_it(headline, s, h)]
