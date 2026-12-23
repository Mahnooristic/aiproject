"""Person-name normalisation and similarity for faculty matching.

* normalisation: titles (Dr, Prof, Mr, Ms, Engr, Hafiz is kept: it is part of many names), punctuation,
  case, spacing, and the common spellings of the same name (Mohammad / Muhammed / Mohd -> muhammad);
* similarity: RapidFuzz token ratios plus a character-trigram embedding (TF-IDF style vectors, cosine).
  The embedding is computed locally from the names themselves: no neural model is downloaded.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Iterable

from rapidfuzz import fuzz

_TITLES = {"dr", "prof", "professor", "mr", "mrs", "ms", "miss", "engr", "sir", "madam", "lecturer"}
# spellings of the same name as they occur in Pakistani timetables
_SPELLINGS = {
    "mohammad": "muhammad", "mohammed": "muhammad", "muhammed": "muhammad", "mohamed": "muhammad",
    "muhamad": "muhammad", "mohd": "muhammad", "md": "muhammad", "muhmmad": "muhammad",
    "ahmad": "ahmed", "mehmood": "mahmood", "mahmud": "mahmood", "rehman": "rahman",
    "hussain": "husain", "hussein": "husain", "husnain": "hasnain", "zahoor": "zahur",
    "yaseen": "yasin", "saddique": "siddique", "sadique": "siddique", "faruq": "farooq", "qurashi": "qureshi",
    "fatimah": "fatima", "mariam": "maryam", "javeed": "javed",
}


def tokens(name: str) -> list[str]:
    s = name.lower()
    s = re.sub(r"\([^)]*\)", " ", s)  # department in brackets
    s = re.sub(r"[^a-z\s]", " ", s.replace(".", ". "))
    out = []
    for w in s.split():
        if w in _TITLES:
            continue
        out.append(_SPELLINGS.get(w, w))
    # "Ul", "Ur", "Ud" particles: "Zain Ul Abidin" == "Zain-ul-Abidin" == "Zainul Abidin"
    joined: list[str] = []
    for w in out:
        if joined and w in ("ul", "ur", "ud", "un") and len(joined[-1]) > 1:
            joined[-1] = joined[-1] + w
        else:
            joined.append(w)
    return joined


def normalize(name: str) -> str:
    """Comparable key: 'Dr.Rab Nawaz(CS)' -> 'rab nawaz'; 'Dr. Mohammad Imran' -> 'muhammad imran'."""
    return " ".join(tokens(name))


def _expand_initial(a: list[str], b: list[str]) -> list[str]:
    """'m imran saeed' vs 'muhammad imran saeed': a one-letter token stands for the other name's word."""
    if len(a) != len(b):
        return a
    return [y if (len(x) == 1 and y.startswith(x)) else x for x, y in zip(a, b)]


def _trigrams(s: str) -> Counter:
    s = f"  {s} "
    return Counter(s[i:i + 3] for i in range(len(s) - 2))


class NameIndex:
    """Character-trigram embeddings of a set of names, weighted by inverse frequency (rare trigrams such as
    the ones in a surname count more than 'muh' / 'mad')."""

    def __init__(self, names: Iterable[str]):
        self.names = list(dict.fromkeys(names))
        df: Counter = Counter()
        for n in self.names:
            df.update(set(_trigrams(n)))
        self._idf = {g: math.log((1 + len(self.names)) / (1 + c)) + 1 for g, c in df.items()}

    def _vec(self, s: str) -> dict:
        v = {g: c * self._idf.get(g, math.log(1 + len(self.names)) + 1) for g, c in _trigrams(s).items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {g: x / norm for g, x in v.items()}

    def cosine(self, a: str, b: str) -> float:
        va, vb = self._vec(a), self._vec(b)
        return sum(x * vb.get(g, 0.0) for g, x in va.items())


def similarity(query: str, candidate: str, index: NameIndex) -> float:
    """0..100 for two normalised names."""
    q, c = query.split(), candidate.split()
    q2 = " ".join(_expand_initial(q, c))
    c2 = " ".join(_expand_initial(c, q))
    sort = fuzz.token_sort_ratio(q2, c2)
    subset = fuzz.token_set_ratio(q2, c2)
    if min(len(q), len(c)) < 2:  # one-word names: a subset match ("imran" in "muhammad imran") proves little
        subset = min(subset, sort)
    emb = index.cosine(q2, c2) * 100
    score = 0.5 * sort + 0.25 * subset + 0.25 * emb
    # every word of the shorter name (at least two words) appears in the longer one: "Muhammad Imran" is
    # a plausible short form of "Muhammad Imran Qureshi" and must be offered, never chosen automatically
    short, long_ = sorted((q2.split(), c2.split()), key=len)
    if len(short) >= 2 and set(short) <= set(long_) and short != long_:
        score = max(score, 85.0)
    if q2 == c2 and q != c:  # equal only after expanding an initial ("M." = Muhammad?): likely, not certain
        return 95.0
    return round(min(score, 99.0) if q != c else 100.0, 1)
