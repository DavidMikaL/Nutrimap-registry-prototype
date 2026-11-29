"""Which source records might be this ingredient. Proposes only; nothing here writes.

Two signals, in this order:

1. **Text.** Whole-word, stemmed, dictionary-folded overlap between the ingredient's name
   and the record's names (lexicon.py), so "Zucchini roh" meets "Squash, summer, zucchini".
2. **Nutrient agreement.** Whether the candidate's values agree with what the ingredient
   already resolves to. A record that really is the same food corroborates the records
   already attached; one that is not tends to disagree by a lot. Empty for an ingredient's
   first record, stronger with every one after, which is why linking goes source by source.
"""

import math
import re
import sqlite3
from dataclasses import dataclass

from nutrimap_registry_prototype import lexicon as lexicon_module
from nutrimap_registry_prototype import sources
from nutrimap_registry_prototype.lexicon import Lexicon

# Words that describe state or packaging rather than the food. Preparation is compared on
# its own, so here it is noise. German as lexicon.words() delivers it (umlauts flattened).
STOPWORDS = {
    "raw", "cooked", "boiled", "steamed", "baked", "roasted", "fried", "dried", "canned",
    "frozen", "fresh", "with", "without", "and", "or", "of", "the", "in", "includes",
    "including", "skin", "all", "varieties", "variety", "unprepared", "prepared", "plain",
    "regular", "commercial", "nfs", "type", "salt", "unsalted", "salted", "added",
    "drained", "solids", "peel", "peeled", "whole", "ground", "chopped", "sliced", "pieces",
    "dehydrated", "uncooked", "tinned",
    "roh", "gekocht", "gegart", "gedunstet", "gebraten", "gegrillt", "gebacken", "frittiert",
    "geschmort", "blanchiert", "getrocknet", "konserve", "tiefgefroren", "frisch", "mit",
    "ohne", "und", "oder",
}

# Below this share of the ingredient's words in the record's names, a record is not shown.
MIN_PARTIAL = 0.5


def tokens(text: str, lexicon: Lexicon) -> set[str]:
    """The content words of a name, with different names for one food collapsed."""
    return lexicon.concepts(lexicon_module.words(text), skip=STOPWORDS)


def score(wanted: set, secondary: set, record: set) -> tuple[bool, float, int]:
    """(full, partial, surplus): all wanted words present; share present, plus a quarter
    for the secondary words; how many record words neither side asked for."""
    if not wanted:
        return False, 0.0, len(record)
    hit = len(wanted & record) / len(wanted)
    bonus = len(secondary & record) / len(secondary) if secondary else 0.0
    return hit == 1.0, hit + 0.25 * bonus, len(record - wanted - secondary)


# --- nutrient agreement ----------------------------------------------------------------

# Calibrated in the predecessor project: two tables reporting the same food agree within 2x
# on 80 % of shared values, so 4x is well outside normal disagreement, and five such nutrients are
# needed so that one odd cell cannot carry the verdict.
DISAGREEMENT_RATIO = 4.0
MIN_DISAGREEING = 5

CORROBORATED = "corroborated"
DISAGREES = "disagrees"
THIN = "thin"
NOTHING = "nothing to compare"
VERDICT_ORDER = {CORROBORATED: 0, THIN: 1, NOTHING: 2, DISAGREES: 3}


@dataclass(frozen=True)
class Agreement:
    shared: int
    disagreeing: int
    verdict: str
    worst: tuple | None = None          # (nutrient_key, reference, candidate, ratio)

    def summary(self) -> str:
        if self.verdict == NOTHING:
            return "no shared nutrients to compare"
        if self.verdict == THIN:
            return f"only {self.shared} shared nutrients, too few to judge"
        if self.verdict == DISAGREES:
            key, mine, theirs, ratio = self.worst
            return (f"disagrees on {self.disagreeing} of {self.shared} shared "
                    f"({key} {mine:g} against {theirs:g}, {ratio:.0f}x)")
        return f"agrees on {self.shared - self.disagreeing} of {self.shared} shared"


def compare(rows) -> Agreement:
    """An Agreement from (nutrient_key, reference amount, candidate amount), all > 0."""
    if not rows:
        return Agreement(shared=0, disagreeing=0, verdict=NOTHING)
    disagreeing, worst = 0, None
    for key, mine, theirs in rows:
        ratio = max(mine, theirs) / min(mine, theirs)
        if ratio > DISAGREEMENT_RATIO:
            disagreeing += 1
            if worst is None or ratio > worst[3]:
                worst = (key, mine, theirs, ratio)
    shared = len(rows)
    if disagreeing >= MIN_DISAGREEING:
        verdict = DISAGREES
    elif shared < MIN_DISAGREEING:
        verdict = THIN
    else:
        verdict = CORROBORATED
    return Agreement(shared=shared, disagreeing=disagreeing, verdict=verdict, worst=worst)


def distance(rows) -> float | None:
    """The median of |ln(ratio)|: how far apart two sets of values typically are.

    The verdict only counts 4x differences, which detects a different food but not the wrong
    status: cooked rice against raw differs about 3x on everything and trips nothing. The
    median sees that, and one odd cell cannot move it.
    """
    if not rows:
        return None
    logs = sorted(abs(math.log(theirs / mine)) for _key, mine, theirs in rows)
    middle = len(logs) // 2
    return logs[middle] if len(logs) % 2 else (logs[middle - 1] + logs[middle]) / 2


def resolved_values(conn: sqlite3.Connection, ingredient_id: int) -> dict[str, float]:
    """The ingredient's current value per nutrient, only those above zero. A zero on either
    side is a detection or fortification difference and would drown the signal."""
    return dict(conn.execute(
        "SELECT nutrient_key, amount FROM v_ingredient_nutrients "
        "WHERE ingredient_id = ? AND amount > 0", (ingredient_id,)).fetchall())


def food_values(conn: sqlite3.Connection, food_ids) -> dict[int, dict[str, float]]:
    out = {food_id: {} for food_id in food_ids}
    ids = list(out)
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        marks = ", ".join("?" * len(chunk))
        for food_id, key, amount in conn.execute(
                f"SELECT food_id, nutrient_key, amount FROM food_nutrients "
                f"WHERE amount > 0 AND food_id IN ({marks})", chunk):
            out[food_id][key] = amount
    return out


def against(reference: dict, values: dict) -> list[tuple[str, float, float]]:
    return [(key, reference[key], values[key]) for key in sorted(reference.keys() & values.keys())]


def agreement(conn: sqlite3.Connection, ingredient_id: int, food_id: int) -> Agreement:
    """One candidate against the ingredient's resolved values."""
    values = food_values(conn, [food_id])[food_id]
    return compare(against(resolved_values(conn, ingredient_id), values))


# --- candidates ------------------------------------------------------------------------


def ingredient_preparation(conn: sqlite3.Connection, ingredient_id: int) -> str | None:
    """The ingredient's own preparation, else the one all its active records agree on.
    Disagreeing records give None rather than an invented answer."""
    row = conn.execute("SELECT preparation FROM ingredients WHERE id = ?",
                       (ingredient_id,)).fetchone()
    if row is None:
        raise LookupError(f"no ingredient {ingredient_id}")
    if row[0]:
        return row[0]
    stated = {r[0] for r in conn.execute(
        "SELECT f.preparation FROM ingredient_foods l JOIN foods f ON f.id = l.food_id "
        "JOIN sources s ON s.id = f.source_id "
        "WHERE l.ingredient_id = ? AND s.enabled = 1 AND f.preparation IS NOT NULL",
        (ingredient_id,))}
    return stated.pop() if len(stated) == 1 else None


@dataclass(frozen=True)
class Candidate:
    food_id: int
    source_key: str
    source_food_id: str
    name: str
    name_en: str | None
    category: str | None
    preparation: str | None
    text_score: float
    full: bool
    surplus: int
    preparation_agrees: bool
    agreement: Agreement | None = None
    claimed_by: int | None = None
    claimed_by_name: str | None = None

    def sort_key(self):
        """Text first, then whether the numbers back it up. A full name match outranks a
        partial one however well the numbers agree: a record without the ingredient's words
        is usually a different food with a similar composition. Agreement orders inside a
        tier and pushes an outright disagreement to its bottom."""
        verdict = VERDICT_ORDER[self.agreement.verdict] if self.agreement else 1
        return (not self.full, not self.preparation_agrees, verdict,
                -self.text_score, self.surplus, len(self.name or ""))


def search_needles(text: str, lexicon: Lexicon) -> list[str]:
    """Substrings worth a LIKE for a search: its words, their stems, and every dictionary
    name of every food it mentions. A cheap prefilter before the real scoring."""
    out = []
    for word in (w for w in re.split(r"[^\w]+", (text or "").lower()) if w):
        flat = "".join(lexicon_module.words(word))
        if flat in STOPWORDS or len(word) < 2:
            continue
        for form in (word, lexicon_module.stem(flat)):
            if len(form) >= 2 and form not in out:
                out.append(form)
    for concept in sorted(c[1:] for c in tokens(text, lexicon) if c.startswith("#")):
        for names in lexicon.terms(concept).values():
            for name in names:
                if name not in out:
                    out.append(name)
    return out


def candidates(conn: sqlite3.Connection, *, ingredient_id: int, source_key: str | None = None,
               q: str | None = None, top: int = 10, include_claimed: bool = False,
               compare_values: bool = True) -> list[Candidate]:
    """The best `top` records for this ingredient, best first.

    `q` is the search text and defaults to the ingredient's name. Records linked to any
    ingredient are left out unless `include_claimed`; records rejected for *this*
    ingredient are always left out, or the same wrong candidate would come back forever.
    """
    name = conn.execute("SELECT name FROM ingredients WHERE id = ?",
                        (ingredient_id,)).fetchone()
    if name is None:
        raise LookupError(f"no ingredient {ingredient_id}")
    name = name[0]
    preparation = ingredient_preparation(conn, ingredient_id)

    lexicon = Lexicon.load(conn)
    needle = (q or name or "").strip()
    wanted = tokens(needle, lexicon)
    # When the user typed something else, the ingredient's own name still counts a little.
    secondary = tokens(name, lexicon) - wanted if q else set()

    where = ["""NOT EXISTS (SELECT 1 FROM match_decisions d
                WHERE d.source_key = s.key AND d.source_food_id = f.source_food_id
                  AND d.ingredient_id = :ingredient_id)"""]
    params: dict = {"ingredient_id": ingredient_id}
    if include_claimed:
        # records of *other* ingredients; this one's are already on its ladder
        where.append("(l.food_id IS NULL OR l.ingredient_id <> :ingredient_id)")
    else:
        where.append("l.food_id IS NULL")
    if source_key:
        where.append("s.key = :source_key")
        params["source_key"] = source_key
    hidden = [(s.key, c) for s in sources.ALL for c in s.hidden_categories]
    for n, (key, category) in enumerate(hidden):
        params[f"hk{n}"], params[f"hc{n}"] = key, category
        where.append(f"NOT (s.key = :hk{n} AND coalesce(f.category, '') = :hc{n})")
    # OR rather than AND: score() admits partial matches, and AND would drop exactly those.
    needles = search_needles(needle, lexicon)
    if needles:
        likes = []
        for n, word in enumerate(needles):
            params[f"tok{n}"] = f"%{word}%"
            likes.append(f"lower(f.name || ' ' || coalesce(f.name_en, '')) LIKE :tok{n}")
        where.append("(" + " OR ".join(likes) + ")")

    # Only fixed clauses are joined in here; every value goes through a named parameter.
    rows = conn.execute(f"""
        SELECT f.id, s.key, f.source_food_id, f.name, f.name_en, f.category, f.preparation,
               l.ingredient_id,
               owner.name || ' · ' || coalesce(owner.preparation, 'unspecified')
        FROM foods f
        JOIN sources s ON s.id = f.source_id
        LEFT JOIN ingredient_foods l ON l.food_id = f.id
        LEFT JOIN ingredients owner ON owner.id = l.ingredient_id
        WHERE {' AND '.join(where)}""", params).fetchall()

    found = []
    for row in rows:
        record = tokens(f"{row[3]} {row[4] or ''}", lexicon)
        full, partial, surplus = score(wanted, secondary, record)
        if partial >= MIN_PARTIAL:
            found.append((row, full, partial, surplus))

    reference = resolved_values(conn, ingredient_id) if compare_values else {}
    values = food_values(conn, [r[0][0] for r in found]) if compare_values else {}
    out = []
    for row, full, partial, surplus in found:
        (food_id, key, source_food_id, record_name, name_en, category, record_prep,
         claimed_by, claimed_name) = row
        out.append(Candidate(
            food_id=food_id, source_key=key, source_food_id=source_food_id, name=record_name,
            name_en=name_en, category=category, preparation=record_prep,
            text_score=partial, full=full, surplus=surplus,
            preparation_agrees=(preparation is None or record_prep is None
                                or preparation == record_prep),
            agreement=compare(against(reference, values[food_id])) if compare_values else None,
            claimed_by=claimed_by, claimed_by_name=claimed_name,
        ))
    out.sort(key=Candidate.sort_key)
    return out[:top]
