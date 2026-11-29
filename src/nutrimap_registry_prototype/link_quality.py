"""How well a link that already exists fits its ingredient. Reads only.

A candidate is ranked before anyone links it (matching.py); a link is judged after. The
questions are the same three: does the name fit, do the numbers fit, is it the right
status (raw, cooked ...). But the numbers are compared against a *reference* built from the
ingredient's trusted links, never from the link itself, which would only agree with itself.
Trusted means: the record from the base source (BLS) or a link a person has confirmed.

The weights below are a first guess from the predecessor project, not a calibration. The GUI only
sorts by the result, so they decide which link the user looks at first, nothing more.
"""

import math
import sqlite3
from dataclasses import dataclass

from nutrimap_registry_prototype import sources
from nutrimap_registry_prototype.lexicon import Lexicon
from nutrimap_registry_prototype.matching import (
    DISAGREEMENT_RATIO,
    MIN_DISAGREEING,
    NOTHING,
    THIN,
    Agreement,
    against,
    compare,
    distance,
    tokens,
)

BASE_SOURCE_KEY = sources.BLS.key

STATUS_MATCH = "match"
STATUS_UNSTATED = "unstated"
STATUS_MISMATCH = "mismatch"

# Badness in 0..1, higher is worse.
WEIGHT_TEXT = 0.35
WEIGHT_NUTRIENTS = 0.45
WEIGHT_STATUS = 0.20
SURPLUS_PENALTY = 0.05          # per record word the ingredient does not have, up to 6
UNTESTED_NUTRIENTS = 0.5        # nothing to compare against: unknown, not good
THIN_NUTRIENTS = 0.4
STATUS_PENALTY = {STATUS_MATCH: 0.0, STATUS_UNSTATED: 0.3, STATUS_MISMATCH: 1.0}
# A sibling status "fits better" when its typical distance is this much smaller, as a share
# and in absolute terms; ln(1.25) keeps two near-identical variants from flip-flopping.
BETTER_FIT_SHARE = 0.6
BETTER_FIT_MARGIN = math.log(1.25)
BETTER_FIT_SCORE = 0.9


@dataclass(frozen=True)
class Quality:
    food_id: int
    ingredient_id: int
    text: float
    agreement: Agreement
    distance: float | None
    status: str
    record_preparation: str | None
    better_fit: str | None       # a sibling status whose reference this record fits better
    score: float                 # 0 fits, 1 does not

    def status_summary(self, wanted: str | None) -> str:
        if self.better_fit:
            return f"fits '{self.better_fit}' better than '{wanted or 'unspecified'}'"
        if self.status == STATUS_MISMATCH:
            return f"record says {self.record_preparation}, this is {wanted}"
        if self.status == STATUS_UNSTATED:
            return "record states no preparation" if wanted else "no status set to check"
        return f"status {wanted} matches"


def text_fit(ingredient_name: str, record_names: str, lexicon: Lexicon) -> float:
    """The share of the ingredient's words the record has, less a little for each word the
    record has on top: "Oat milk" contains all of "Oats" and is not oats."""
    mine = tokens(ingredient_name, lexicon)
    theirs = tokens(record_names, lexicon)
    if not mine:
        return 0.0
    hit = len(mine & theirs) / len(mine)
    return max(0.0, hit - SURPLUS_PENALTY * min(len(theirs - mine), 6))


def _status(wanted, stated) -> str:
    if not wanted or not stated:
        return STATUS_UNSTATED
    return STATUS_MATCH if wanted == stated else STATUS_MISMATCH


def _nutrient_badness(agreement: Agreement, typical: float | None) -> float:
    if agreement.verdict == NOTHING:
        return UNTESTED_NUTRIENTS
    share = agreement.disagreeing / agreement.shared
    spread = min(1.0, (typical or 0.0) / math.log(DISAGREEMENT_RATIO))
    bad = max(share, spread)
    return max(bad, THIN_NUTRIENTS) if agreement.verdict == THIN else bad


def qualities(conn: sqlite3.Connection, ingredient_ids=None) -> dict[int, Quality]:
    """{food_id: Quality} for every link, or for the links of the given ingredients.

    A sibling is another ingredient of the same name in another status (raw / cooked rice).
    Siblings are always loaded, because the status check compares against them too.
    """
    lexicon = Lexicon.load(conn)
    ingredients = {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT id, name, preparation FROM ingredients")}
    by_base: dict[str, list[int]] = {}
    for ingredient_id, (name, _prep) in ingredients.items():
        by_base.setdefault(name.strip().lower(), []).append(ingredient_id)

    wanted = None
    scope_sql, params = "", []
    if ingredient_ids is not None:
        wanted = set(ingredient_ids)
        scope = {sibling for i in wanted if i in ingredients
                 for sibling in by_base[ingredients[i][0].strip().lower()]}
        if not scope:
            return {}
        scope_sql = f"WHERE l.ingredient_id IN ({', '.join('?' * len(scope))})"
        params = sorted(scope)

    links = conn.execute(f"""
        SELECT l.ingredient_id, l.food_id, l.state, s.key, f.name, f.name_en, f.preparation
        FROM ingredient_foods l
        JOIN foods f ON f.id = l.food_id
        JOIN sources s ON s.id = f.source_id
        {scope_sql}
        ORDER BY s.priority, l.priority, l.food_id""", params).fetchall()
    if not links:
        return {}

    values: dict[int, dict[str, float]] = {}
    for food_id, key, amount in conn.execute(f"""
            SELECT n.food_id, n.nutrient_key, n.amount
            FROM food_nutrients n JOIN ingredient_foods l ON l.food_id = n.food_id
            {scope_sql} {'AND' if scope_sql else 'WHERE'} n.amount > 0""", params):
        values.setdefault(food_id, {})[key] = amount

    trusted: dict[int, list[int]] = {}
    for ingredient_id, food_id, state, source_key, *_ in links:
        if state == "confirmed" or source_key == BASE_SOURCE_KEY:
            trusted.setdefault(ingredient_id, []).append(food_id)

    def reference(ingredient_id, without=None) -> dict[str, float]:
        out = {}
        for food_id in trusted.get(ingredient_id, ()):
            if food_id != without:
                for key, amount in values.get(food_id, {}).items():
                    out.setdefault(key, amount)
        return out

    out = {}
    for ingredient_id, food_id, _state, _key, name, name_en, stated in links:
        if wanted is not None and ingredient_id not in wanted:
            continue
        ingredient_name, ingredient_prep = ingredients[ingredient_id]
        rows = against(reference(ingredient_id, without=food_id), values.get(food_id, {}))
        agreement_, typical = compare(rows), distance(rows)
        status = _status(ingredient_prep, stated)

        # Only where the record does not itself state the wanted status: boiled and raw
        # vegetables barely differ, and a different cultivar would look like a wrong status.
        better = None
        if status != STATUS_MATCH and agreement_.shared >= MIN_DISAGREEING:
            best = typical
            for sibling in by_base[ingredient_name.strip().lower()]:
                if sibling == ingredient_id:
                    continue
                sibling_rows = against(reference(sibling), values.get(food_id, {}))
                if len(sibling_rows) < MIN_DISAGREEING:
                    continue
                theirs = distance(sibling_rows)
                if theirs < best * BETTER_FIT_SHARE and theirs + BETTER_FIT_MARGIN < typical:
                    best, better = theirs, ingredients[sibling][1] or "unspecified"

        text = text_fit(ingredient_name, f"{name} {name_en or ''}", lexicon)
        score = (WEIGHT_TEXT * (1.0 - text)
                 + WEIGHT_NUTRIENTS * _nutrient_badness(agreement_, typical)
                 + WEIGHT_STATUS * STATUS_PENALTY[status])
        if better:
            score = max(score, BETTER_FIT_SCORE)
        out[food_id] = Quality(
            food_id=food_id, ingredient_id=ingredient_id, text=text, agreement=agreement_,
            distance=typical, status=status, record_preparation=stated, better_fit=better,
            score=min(1.0, score))
    return out


def link_quality(conn: sqlite3.Connection, ingredient_id: int, food_id: int) -> Quality | None:
    """The Quality of one link, or None if the record is not linked to that ingredient."""
    found = qualities(conn, [ingredient_id]).get(food_id)
    return found if found and found.ingredient_id == ingredient_id else None
