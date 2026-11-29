"""The food dictionary: every name of one food, in English and German, under one concept.

"pineapple" and "Ananas" are the concept `pineapple`; "pasta", "noodle" and "Nudel" are
`pasta`. The lexicon answers two questions:

  concepts(text)   which foods a text names, so a German ingredient name and an English
                   record name can be compared word for word;
  expand(q)        every name of the foods a search mentions, so "Ananas" finds "Pineapples".

Deliberately crude: lowercase, umlauts flattened, plural endings stripped, and a German
compound is recognised by a known word at its start or end ("Vollkornnudeln" is wholegrain
+ pasta). It is for *finding* candidates; whether two records are the same food is decided
by comparing their numbers (matching.py) and, finally, by a person.
"""

import re
import sqlite3

LANGUAGES = ("en", "de")

# A German compound part shorter than this is not trusted: "ei" (egg) ends half the language.
MIN_COMPOUND_PART = 4
# A typed prefix shorter than this does not look names up: "an" would match too much.
MIN_PREFIX = 3

_FLATTEN = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "ß": "ss", "é": "e", "è": "e"})


def words(text: str) -> list[str]:
    """Lowercase words with umlauts flattened, in order. No stemming."""
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower().translate(_FLATTEN)).split()


def stem(word: str) -> str:
    """One form for singular and plural, English and German. Not a real stemmer: it is
    applied to both sides of every comparison, so it only has to be consistent.
    "olives"/"olive" both become "oliv", "Bohnen"/"Bohne" both become "bohn"."""
    if len(word) <= 3:
        return word
    if word.endswith("ies"):
        word = word[:-3] + "y"
    elif word.endswith(("ches", "shes", "sses", "xes", "oes")):
        word = word[:-2]
    elif word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    if len(word) > 4 and word.endswith(("eln", "ern")):
        word = word[:-1]
    elif len(word) > 4 and word.endswith("en"):
        word = word[:-2]
    elif len(word) > 3 and word.endswith("e"):
        word = word[:-1]
    return word


def _key(term: str) -> str:
    return " ".join(stem(w) for w in words(term))


class Lexicon:
    """The dictionary in memory. Build with Lexicon.load(conn); an empty one is valid."""

    def __init__(self, rows=()):
        self._single = {}      # stemmed word -> {concept}
        self._phrase = {}      # stemmed multi-word term -> {concept}
        self._parts = {}       # stemmed German word -> {concept}, for reading compounds
        self._terms = {}       # concept -> [(lang, term as stored)]
        for concept, lang, term in rows:
            self._terms.setdefault(concept, []).append((lang, term))
            key = _key(term)
            if not key:
                continue
            if " " in key:
                self._phrase.setdefault(key, set()).add(concept)
            else:
                self._single.setdefault(key, set()).add(concept)
                if lang == "de" and len(key) >= MIN_COMPOUND_PART:
                    self._parts.setdefault(key, set()).add(concept)
        # longest phrase first, so "sweet potato" is found before "potato"
        self._by_length = sorted(self._phrase, key=lambda k: (-k.count(" "), k))

    @classmethod
    def load(cls, conn: sqlite3.Connection) -> "Lexicon":
        return cls(conn.execute("SELECT concept, lang, term FROM food_terms ORDER BY id"))

    def __bool__(self):
        return bool(self._terms)

    def concepts(self, text_or_words, skip=()) -> set[str]:
        """What a text names: "#concept" where the dictionary knows the word, the stemmed
        word itself where it does not.

        A phrase is also recognised with its words apart or reversed, because that is how
        the sources write: "Peppers, sweet, green" is a sweet pepper. Words in `skip` are
        dropped only after phrases were looked for: "whole" is noise, "whole grain" is not.
        """
        raw = words(text_or_words) if isinstance(text_or_words, str) else list(text_or_words)
        stems = [stem(w) for w in raw]
        out = set()
        for key in self._by_length:
            parts = key.split(" ")
            if all(part in stems for part in parts):
                out.update("#" + c for c in self._phrase[key])
                keep = [i for i, word in enumerate(stems) if word not in parts]
                raw, stems = [raw[i] for i in keep], [stems[i] for i in keep]
        for word, stemmed in zip(raw, stems, strict=True):
            if word in skip:
                continue
            found = self._single.get(stemmed) or self._compound(stemmed)
            if found:
                out.update("#" + c for c in found)
            else:
                out.add(stemmed)
        return out

    def _compound(self, word: str) -> set[str]:
        """A German compound, read by the known word at its start and at its end."""
        if len(word) < MIN_COMPOUND_PART + 3:
            return set()
        found = set()
        for part, concepts in self._parts.items():
            if len(part) < len(word) and (word.startswith(part) or word.endswith(part)):
                found |= concepts
        return found

    def concept_ids(self, text: str) -> set[str]:
        """Only the concepts a text names, without the leftover words."""
        return {c[1:] for c in self.concepts(text) if c.startswith("#")}

    def terms(self, concept: str) -> dict[str, list[str]]:
        """{'en': [...], 'de': [...]} for one concept, in stored order."""
        out = {lang: [] for lang in LANGUAGES}
        for lang, term in self._terms.get(concept, []):
            out[lang].append(term)
        return out

    def expand(self, q: str) -> list[str]:
        """`q` plus every stored name of every food it mentions. A half-typed word counts
        too: "anan" is the start of "ananas", so it already finds the pineapple."""
        q = (q or "").strip()
        if not q:
            return []
        found = self.concept_ids(q)
        typed = _key(q)
        if len(typed) >= MIN_PREFIX:
            for table in (self._single, self._phrase):
                for key, concepts in table.items():
                    if key.startswith(typed):
                        found |= concepts
        out = [q]
        for concept in sorted(found):
            for _lang, term in self._terms.get(concept, []):
                if term.lower() not in (t.lower() for t in out):
                    out.append(term)
        return out


# --- editing ---------------------------------------------------------------------------


def concept_for(conn: sqlite3.Connection, name: str) -> str:
    """The concept a name belongs to, or a new slug if the dictionary has none.
    Prefers a concept for the *whole* text: "Olive oil" must not land on "olive"."""
    lexicon = Lexicon.load(conn)
    key = _key(name)
    for table in (lexicon._phrase, lexicon._single):
        if key in table:
            return sorted(table[key])[0]
    return "_".join(words(name)) or "unnamed"


def get_terms(conn: sqlite3.Connection, concept: str) -> dict[str, list[str]]:
    out = {lang: [] for lang in LANGUAGES}
    for lang, term in conn.execute(
            "SELECT lang, term FROM food_terms WHERE concept = ? ORDER BY id", (concept,)):
        out[lang].append(term)
    return out


def set_terms(conn: sqlite3.Connection, concept: str, terms: dict) -> dict[str, list[str]]:
    """Replace one concept's names. `terms` is {'en': [...], 'de': [...]}. The caller commits."""
    conn.execute("DELETE FROM food_terms WHERE concept = ?", (concept,))
    rows = []
    for lang in LANGUAGES:
        seen = set()
        for term in terms.get(lang) or []:
            term = " ".join((term or "").split()).lower()
            if term and term not in seen:
                seen.add(term)
                rows.append((concept, lang, term))
    conn.executemany("INSERT INTO food_terms (concept, lang, term) VALUES (?, ?, ?)", rows)
    return get_terms(conn, concept)


def seed_rows(terms: dict) -> list[tuple[str, str, str]]:
    """(concept, lang, term) rows from a {concept: (english, german)} dict."""
    return [(concept, lang, term)
            for concept, (english, german) in sorted(terms.items())
            for lang, names in (("en", english), ("de", german))
            for term in names]
