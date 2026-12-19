"""Search in an export: BM25 over weighted fields, with Swedish endings, compounds and the package's own aliases.

A word that many facts share ("sjukfrånvaro" in a package about sickness absence) says little about which fact is
meant, so it weighs less than a rare one. No dependency and no stored index: the index is built in memory the first
time an export is searched, and is reused as long as the same export object is.

What a query word can match, and how much that counts (see _strength and _alternatives):
the word itself, the word with another common ending, a part of a compound, the last part of another compound,
and the other words of its group in the manifest's search_aliases.
"""

from __future__ import annotations

import datetime as dt
import math
import re
import threading
from collections.abc import Iterable
from typing import Any

from .rules import needs_recheck

_WORD = re.compile(r"[\wåäöÅÄÖ]+", re.UNICODE)
# Common Swedish endings, longest first. Only used to compare words, never shown.
_ENDINGS = ("ningarna", "ningar", "ningen", "arnas", "ernas", "ornas", "arna", "erna", "orna", "heten", "heter",
            "ande", "ende", "aste", "are", "ast", "ens", "ets", "ar", "er", "or", "en", "et", "na", "a", "e", "s")
# Function words in questions. They are ignored when the query has other words too.
STOPWORDS = frozenset("""
alla allt än är att av bara blev bli blir då de dem den denna deras dess det detta dig din dina ditt du där efter eller
en er ett få får för från ha hade han har henne hon hos hur i ifall in inom inte jag ju kan kunde man med mellan men mer
mig min mina mitt mot mycket någon något några när nu och också om oss på så sådan sådana säga ska skall skulle som till
under upp ut utan vad var vara varför vår våra vart vårt vem vet vi vid vilka vilken vilket vill åt över
a an and are as at be by can do does for from had has have how if in is it its of on or our should that the their there
these they this to was we were what when which who why will with you your
""".split())

FIELDS = {"title": 3.0, "aliases": 2.5, "id": 1.0, "statement": 1.0, "value": 0.6, "topics": 0.5}
K1, B = 1.2, 0.6
EXACT, ENDING, PART, HEAD, COMPOUND = 1.0, 0.95, 0.6, 0.3, 0.3
ALIAS = 0.5  # a word reached through search_aliases counts less than the word itself


def tokens(text: str) -> list[str]:
    return [t for t in (w.casefold() for w in _WORD.findall(text)) if len(t) >= 2]


def stem(word: str) -> str:
    """A light Swedish stem: the word without its longest common ending, if at least four letters remain."""
    for e in _ENDINGS:
        if word.endswith(e) and len(word) - len(e) >= 4:
            return word[: -len(e)]
    return word


def _common_suffix(a: str, b: str) -> int:
    n = 0
    while n < min(len(a), len(b)) and a[-1 - n] == b[-1 - n]:
        n += 1
    return n


def _strength(token: str, token_stem: str, word: str, word_stem: str) -> float:
    """How well a word in a fact matches a query word: 0 for no match, 1 for the same word."""
    if token == word:
        return EXACT
    if token_stem == word_stem and len(token_stem) >= 4:
        return ENDING
    if (len(token_stem) >= 4 and token_stem in word) or (len(token) == 3 and word.startswith(token)):
        return PART  # skift – skiftarbete
    if len(word_stem) >= 5 and token.startswith(word_stem) and len(token) - len(word_stem) >= 3:
        return HEAD  # kommunanställda – kommun
    if len(token) >= 9:
        # Two compounds with the same last part, each with a first part of its own (lönekostnader –
        # personalkostnader). A word that is only the last part (semesterlagen – lagen) does not count.
        n = _common_suffix(token, word)
        if n >= 6 and len(token) - n >= 3 and len(word) - n >= 3:
            return COMPOUND
    return 0.0


def _leaves(value: Any) -> Iterable[str]:
    """The text in a structured value, without its field names."""
    if isinstance(value, dict):
        for v in value.values():
            yield from _leaves(v)
    elif isinstance(value, list):
        for v in value:
            yield from _leaves(v)
    elif value is not None and not isinstance(value, bool):
        yield str(value)


def _fact_fields(f: dict[str, Any], topic_labels: dict[str, str]) -> dict[str, str]:
    return {"title": f["title"], "aliases": " ".join(f.get("aliases") or []), "id": f["id"].replace("-", " "),
            "statement": f["statement"], "value": " ".join(_leaves(f.get("value"))),
            "topics": " ".join([f["type"], *(f"{t} {topic_labels.get(t, '')}" for t in f["topics"])])}


class Index:
    """BM25F over short documents, each a dict of field name -> text."""

    def __init__(self, docs: list[dict[str, str]], aliases: list[list[str]]):
        self.n = len(docs)
        self.aliases = [[t.casefold() for t in group] for group in aliases]
        fields = [{k: tokens(v) for k, v in d.items()} for d in docs]
        avg = {k: (sum(len(f[k]) for f in fields) / self.n or 1.0) for k in (docs[0] if docs else {})}
        self.postings: dict[str, dict[int, float]] = {}
        for i, f in enumerate(fields):
            for k, words in f.items():
                if words:
                    w = FIELDS.get(k, 1.0) / (1 - B + B * len(words) / avg[k])
                    for t in words:
                        p = self.postings.setdefault(t, {})
                        p[i] = p.get(i, 0.0) + w
        self.stems = {w: stem(w) for w in self.postings}
        self._cache: dict[str, tuple[dict[int, float], dict[int, float]]] = {}

    def _word(self, token: str) -> tuple[dict[int, float], dict[int, float]]:
        """For each document: the weighted frequency of a query word, and the strength of its best match."""
        if token not in self._cache:
            if len(self._cache) > 5000:
                self._cache.clear()
            s, freq, best = stem(token), {}, {}
            for word, docs in self.postings.items():
                m = _strength(token, s, word, self.stems[word])
                if m:
                    for i, w in docs.items():
                        freq[i] = freq.get(i, 0.0) + m * w
                        best[i] = max(best.get(i, 0.0), m)
            self._cache[token] = (freq, best)
        return self._cache[token]

    def _term(self, term: str) -> tuple[dict[int, float], dict[int, float]]:
        """A word, or a phrase: a phrase matches a document that has all of its words."""
        parts = [self._word(t) for t in tokens(term)]
        if not parts:
            return {}, {}
        both = set.intersection(*(set(p[0]) for p in parts))
        return {i: min(p[0][i] for p in parts) for i in both}, {i: min(p[1][i] for p in parts) for i in both}

    def _alternatives(self, token: str) -> list[str]:
        s = stem(token)
        out: list[str] = []
        for group in self.aliases:
            if any(token == t or s == stem(t) for t in group):
                out += [t for t in group if t != token and stem(t) != s and t not in out]
        return out

    def scores(self, query: str) -> dict[int, float]:
        """Documents that match enough of the query, with their scores. One or two words: any match. Longer queries:
        half of the words, but never more than three, so that a whole question can be used as a query."""
        words = list(dict.fromkeys(tokens(query)))
        words = [w for w in words if w not in STOPWORDS] or words
        need = 1 if len(words) <= 2 else min(3, (len(words) + 1) // 2)
        total: dict[int, float] = {}
        matched: dict[int, int] = {}
        for token in words:
            freq, best = (dict(x) for x in self._word(token))
            for alt in self._alternatives(token):
                f2, b2 = self._term(alt)
                for i, v in f2.items():
                    if ALIAS * v > freq.get(i, 0.0):
                        freq[i] = ALIAS * v
                    best[i] = max(best.get(i, 0.0), ALIAS * b2[i])
            if not freq:
                continue
            df = sum(best.values())  # weak matches make a word look less common than exact ones do
            idf = math.log(1 + (self.n - df + 0.5) / (df + 0.5))
            for i, v in freq.items():
                total[i] = total.get(i, 0.0) + idf * v * (K1 + 1) / (v + K1)
                matched[i] = matched.get(i, 0) + 1
        return {i: v * (0.5 + 0.5 * matched[i] / len(words)) for i, v in total.items() if matched[i] >= need}


_LOCK = threading.Lock()
_INDEXES: list[tuple[dict[str, Any], dict[str, Index]]] = []  # the most recently searched exports


def _indexes(export: dict[str, Any]) -> dict[str, Index]:
    with _LOCK:
        for item in _INDEXES:
            if item[0] is export:
                return item[1]
        pkg = export["package"]
        aliases = pkg.get("search_aliases") or []
        labels = {t["id"]: t["label"] for t in pkg.get("topics") or []}
        out = {"facts": Index([_fact_fields(f, labels) for f in export["facts"]], aliases),
               "notes": Index([_note_fields(n) for n in all_notes(export)], aliases)}
        _INDEXES.insert(0, (export, out))
        del _INDEXES[8:]
        return out


def all_notes(export: dict[str, Any]) -> list[dict[str, Any]]:
    """Open questions and source conflicts, each with its kind."""
    return ([{**q, "kind": "open_question"} for q in export.get("open_questions") or []]
            + [{**c, "kind": "conflict"} for c in export.get("conflicts") or []])


def _note_fields(n: dict[str, Any]) -> dict[str, str]:
    if n["kind"] == "open_question":
        return {"title": n["question"], "id": n["id"].replace("-", " "),
                "statement": " ".join(x for x in (n.get("answer"), n.get("note")) if x)}
    return {"title": n["subject"], "id": n["id"].replace("-", " "),
            "statement": " ".join([o["value"] for o in n["observations"]] + [n["resolution"].get("explanation") or ""])}


def search(export: dict[str, Any], today: dt.date, query: str = "", topic: str | None = None, type: str | None = None,
           status: str | None = None, needs_review: bool | None = None) -> list[dict[str, Any]]:
    """Facts matching the query and filters, best first. An empty query lists every fact that matches the filters.
    A fact type's search_weight in the manifest lifts (or lowers) its facts."""
    def wanted(f: dict[str, Any]) -> bool:
        if (topic and topic not in f["topics"]) or (type and f["type"] != type) or (status and f["status"] != status):
            return False
        return needs_review is None or needs_review == (
            f["review"]["needs_rereview"] or needs_recheck(f.get("review_by_effective"), today))

    facts = export["facts"]
    if not tokens(query):
        return sorted((f for f in facts if wanted(f)), key=lambda f: f["id"])
    types = export["package"]["fact_types"]
    hits = [(s * (types.get(facts[i]["type"]) or {}).get("search_weight", 1.0), facts[i])
            for i, s in _indexes(export)["facts"].scores(query).items() if wanted(facts[i])]
    hits.sort(key=lambda h: (-round(h[0], 9), h[1]["id"]))
    return [f for _, f in hits]


def search_notes(export: dict[str, Any], query: str, limit: int = 3) -> list[dict[str, Any]]:
    """Open questions and source conflicts that match the query, best first."""
    if not tokens(query):
        return []
    notes = all_notes(export)
    hits = sorted(_indexes(export)["notes"].scores(query).items(), key=lambda h: (-round(h[1], 9), notes[h[0]]["id"]))
    return [notes[i] for i, _ in hits[:limit]]
