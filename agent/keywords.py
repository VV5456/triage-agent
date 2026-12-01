"""Deterministic keyword extraction for search queries (no LLM needed).

GitHub issue search ANDs every term, so long queries usually return nothing. These helpers
build short queries from an issue, and shorten queries that came back (nearly) empty.
"""

import re

STOPWORDS = set(
    """a an the and or but if of to in on at by for with from into onto as is are was were be been being
    it its this that these those there their they them we our you your i my me not no nor do does did
    doing done can could should would will shall may might must have has had having when where which
    who whom why how what than then so too very just also only even still yet again instead about
    after before during while because until over under between through using use used uses without
    within some any all each every both either neither more most less least other another such same
    new old get gets got set sets via vs etc eg ie bug issue error fails failing failed works working
    wrong unexpected behavior behaviour expected actual when trying try tried does doesn't don't isn't
    pydantic model models field fields value values type types""".split()
)

IDENT = re.compile(r"`([^`\n]{2,60})`")
CODEY = re.compile(r"\b(?:[A-Z][a-z0-9]+[A-Z]\w*|\w+_\w+|\w+\(\))")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9_]{2,}")


def significant_words(text: str) -> list[str]:
    seen, out = set(), []
    for w in WORD.findall(text or ""):
        lw = w.lower()
        if lw not in STOPWORDS and lw not in seen:
            seen.add(lw)
            out.append(w)
    return out


def identifiers(text: str) -> list[str]:
    found = [m.strip("()") for m in IDENT.findall(text or "")] + [m.strip("()") for m in CODEY.findall(text or "")]
    out, seen = [], set()
    for f in found:
        f = re.sub(r"[^\w.]", " ", f).strip()
        if f and f.lower() not in seen and f.lower() not in STOPWORDS and len(f) <= 40:
            seen.add(f.lower())
            out.append(f.split()[0])
    return out


def fallback_queries(title: str, body: str) -> tuple[list[str], list[str]]:
    """Issue queries and code queries built from the title and body."""
    words = significant_words(title)
    ids = identifiers(title) or identifiers(body)
    queries = []
    if words:
        queries.append(" ".join(words[:3]))
    if ids:
        queries.append(" ".join(ids[:2]))
    if len(words) > 3:
        queries.append(" ".join(words[:2]))
    return list(dict.fromkeys(q for q in queries if q)), ids[:2]


def shorter(query: str) -> str | None:
    """A broader version of a query that returned too little: keep its 2 most specific terms."""
    words = significant_words(query)
    if len(words) <= 2:
        return None
    # Identifier-looking terms are the most specific; keep them first.
    ranked = sorted(words, key=lambda w: (not ("_" in w or any(c.isupper() for c in w[1:])), -len(w)))
    return " ".join(ranked[:2])
