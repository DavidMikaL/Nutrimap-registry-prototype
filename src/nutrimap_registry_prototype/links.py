"""Ingredients and the links between them and source records.

A link has a review state. One made automatically (origin 'llm') starts as a **guess**; one
made by hand is **confirmed**. A **rejected** link gives up its record and becomes a row in
`match_decisions`, so the record is not proposed for that ingredient again. A guess already
supplies values: the state says whether a person has looked, not whether the link counts.

A *base* is an ingredient name; its *variants* are the ingredients sharing that name, one
per status (raw, cooked ...). Each variant is linked on its own.

Every function takes `conn` and does not commit; the caller owns the transaction.
"""

import sqlite3
from datetime import UTC, datetime

from nutrimap_registry_prototype import lexicon, link_quality, matching, resolution
from nutrimap_registry_prototype.errors import Refused
from nutrimap_registry_prototype.lexicon import Lexicon

PREPARATIONS = ("raw", "cooked", "canned", "frozen", "dried")
LINK_STATES = ("guess", "confirmed")
SORTS = ("worst", "name")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _status_rank(status) -> int:
    return PREPARATIONS.index(status) if status in PREPARATIONS else len(PREPARATIONS)


def _known(conn, ingredient_id) -> int:
    return conn.execute("SELECT count(*) FROM v_ingredient_nutrients WHERE ingredient_id = ?",
                        (ingredient_id,)).fetchone()[0]


# --- ingredients -----------------------------------------------------------------------


def create_ingredient(conn: sqlite3.Connection, name: str, preparation: str | None = None, *,
                      food_id: int | None = None) -> int:
    """A new base, or a new status of an existing one. With `food_id` that record is linked
    at once as confirmed: picking it as the starting point is a decision, not a guess."""
    name = " ".join((name or "").split())
    if not name:
        raise Refused("an ingredient needs a name")
    if preparation is not None and preparation not in PREPARATIONS:
        raise Refused(f"unknown preparation {preparation!r}")
    if conn.execute("SELECT 1 FROM ingredients WHERE lower(name) = lower(?) "
                    "AND preparation IS ?", (name, preparation)).fetchone():
        raise Refused(f"{name!r} ({preparation or 'no status'}) already exists")
    ingredient_id = conn.execute("INSERT INTO ingredients (name, preparation) VALUES (?, ?)",
                                 (name, preparation)).lastrowid
    if food_id is not None:
        link_food(conn, food_id, ingredient_id)
    return ingredient_id


def bases(conn: sqlite3.Connection, *, unconfirmed_only: bool = False, sort: str = "worst",
          q: str | None = None) -> list[dict]:
    """Every base with its variants, link states and the fit of each variant's main link.
    The GUI's left pane.

    A variant's main link is the one that supplies most of its resolved values; ties go to
    the higher-priority source. Its `score` is that link's quality while the link is still
    a guess, else None: a weak guess that only fills a gap must not make a variant look bad
    when the values come mostly from a good link. A base's `score` is its worst variant's.
    `sort="worst"` puts the worst score first, then bases with other unconfirmed or unlinked
    variants, then confirmed ones. `q` goes through the lexicon, so "Ananas" finds pineapple.
    """
    if sort not in SORTS:
        raise Refused(f"unknown sort {sort!r}, want one of {', '.join(SORTS)}")
    quality = link_quality.qualities(conn)
    links: dict[int, list[tuple[int, str]]] = {}
    for ingredient_id, food_id, state in conn.execute("""
            SELECT l.ingredient_id, l.food_id, l.state
            FROM ingredient_foods l
            JOIN foods f ON f.id = l.food_id
            JOIN sources s ON s.id = f.source_id
            ORDER BY s.priority, l.priority, l.food_id"""):
        links.setdefault(ingredient_id, []).append((food_id, state))
    supplied: dict[int, dict[int, int]] = {}
    for ingredient_id, food_id, count in conn.execute("""
            SELECT ingredient_id, food_id, count(*) FROM v_ingredient_nutrients
            GROUP BY ingredient_id, food_id"""):
        supplied.setdefault(ingredient_id, {})[food_id] = count

    grouped: dict[str, dict] = {}
    for ingredient_id, name, preparation in conn.execute(
            "SELECT id, name, preparation FROM ingredients ORDER BY name COLLATE NOCASE, id"):
        mine = links.get(ingredient_id, [])
        guesses = [food_id for food_id, state in mine if state == "guess"]
        counts = supplied.get(ingredient_id, {})
        # max() keeps the first of equals, and `mine` is in source priority order.
        main = max(mine, key=lambda pair: counts.get(pair[0], 0)) if counts else None
        score = None
        if main and main[1] == "guess" and main[0] in quality:
            score = round(quality[main[0]].score, 3)
        base = grouped.setdefault(name.strip().lower(), {"name": name, "variants": []})
        base["variants"].append({
            "ingredient_id": ingredient_id, "status": preparation,
            "known_nutrients": sum(counts.values()),
            "links": len(mine), "guesses": len(guesses),
            "main_food_id": main[0] if main else None,
            "score": score,
            "state": "unlinked" if not mine else ("guess" if guesses else "confirmed"),
        })

    wanted = None
    if q and q.strip():
        lex = Lexicon.load(conn)
        needles = [n.lower() for n in lex.expand(q)]
        concepts = lex.concept_ids(q)

        def wanted(name):
            return (any(n in name.lower() for n in needles)
                    or bool(concepts & lex.concept_ids(name)))

    items = []
    for key, base in grouped.items():
        if wanted and not wanted(base["name"]):
            continue
        variants = sorted(base["variants"],
                          key=lambda v: (_status_rank(v["status"]), v["ingredient_id"]))
        confirmed = all(v["state"] == "confirmed" for v in variants)
        if unconfirmed_only and confirmed:
            continue
        scores = [v["score"] for v in variants if v["score"] is not None]
        items.append({"key": key, "name": base["name"], "variants": variants,
                      "score": max(scores) if scores else None,
                      "guesses": sum(v["guesses"] for v in variants),
                      "confirmed": confirmed})

    if sort == "worst":
        def order(base):
            if base["score"] is not None:
                return (0, -base["score"], base["name"].lower())
            return (2 if base["confirmed"] else 1, 0, base["name"].lower())
        items.sort(key=order)
    else:
        items.sort(key=lambda base: base["name"].lower())
    return items


def ingredient_ladder(conn: sqlite3.Connection, ingredient_id: int) -> dict | None:
    """One variant's links: a rung per source in priority order, each linked record with
    its state and quality, and the rejected records, so all three states are visible."""
    row = conn.execute("SELECT id, name, preparation, notes FROM ingredients WHERE id = ?",
                       (ingredient_id,)).fetchone()
    if row is None:
        return None
    ingredient = dict(row)
    quality = link_quality.qualities(conn, [ingredient_id])
    wins = dict(conn.execute(
        "SELECT food_id, count(*) FROM v_ingredient_nutrients WHERE ingredient_id = ? "
        "GROUP BY food_id", (ingredient_id,)))

    attached: dict[str, list[dict]] = {}
    for link in conn.execute("""
            SELECT f.id, f.source_food_id, f.name, f.name_en, f.category, f.preparation,
                   s.key AS source_key, l.origin, l.state, l.priority, l.decided_at
            FROM ingredient_foods l
            JOIN foods f ON f.id = l.food_id
            JOIN sources s ON s.id = f.source_id
            WHERE l.ingredient_id = ? ORDER BY l.priority, f.id""", (ingredient_id,)):
        record = dict(link)
        record["quality"] = quality.get(record["id"])
        record["wins"] = wins.get(record["id"], 0)   # how many values this record supplies
        attached.setdefault(record["source_key"], []).append(record)

    rejected: dict[str, list[dict]] = {}
    for decision in conn.execute("""
            SELECT d.source_key, d.source_food_id, d.decided_at, d.origin,
                   f.id AS food_id, f.name, f.name_en, f.preparation, l.ingredient_id AS held_by
            FROM match_decisions d
            LEFT JOIN sources s ON s.key = d.source_key
            LEFT JOIN foods f ON f.source_id = s.id AND f.source_food_id = d.source_food_id
            LEFT JOIN ingredient_foods l ON l.food_id = f.id
            WHERE d.ingredient_id = ? ORDER BY d.decided_at, d.id""", (ingredient_id,)):
        rejected.setdefault(decision["source_key"], []).append(dict(decision))

    rungs = [{"source_key": s["key"], "source_name": s["name"], "priority": s["priority"],
              "enabled": bool(s["enabled"]),
              "records": attached.get(s["key"], []), "rejected": rejected.get(s["key"], [])}
             for s in conn.execute("SELECT key, name, priority, enabled FROM sources "
                                   "ORDER BY priority")]
    variants = [dict(r) for r in conn.execute(
        "SELECT id AS ingredient_id, preparation AS status FROM ingredients "
        "WHERE lower(trim(name)) = lower(trim(?)) ORDER BY id", (ingredient["name"],))]
    variants.sort(key=lambda v: (_status_rank(v["status"]), v["ingredient_id"]))
    concept = lexicon.concept_for(conn, ingredient["name"])
    return {
        "ingredient": ingredient,
        "variants": variants,
        "rungs": rungs,
        "known_nutrients": _known(conn, ingredient_id),
        "tracked_total": conn.execute("SELECT count(*) FROM nutrients").fetchone()[0],
        "concept": concept,
        "terms": lexicon.get_terms(conn, concept),
    }


def record_values(conn: sqlite3.Connection, food_id: int,
                  ingredient_id: int | None = None) -> list[dict]:
    """A record's values beside what the ingredient resolves to now. Side by side is what
    makes a link reviewable: the question is "is this the same food as what is attached"."""
    rows = conn.execute("""
        SELECT r.key AS nutrient_key, r.name, r.unit,
               n.amount AS record_amount, n.value_kind, n.origin AS record_origin,
               v.amount AS resolved_amount, v.food_id AS resolved_food_id
        FROM nutrients r
        LEFT JOIN food_nutrients n ON n.nutrient_key = r.key AND n.food_id = ?
        LEFT JOIN v_ingredient_nutrients v ON v.nutrient_key = r.key AND v.ingredient_id = ?
        WHERE n.amount IS NOT NULL OR v.amount IS NOT NULL
        ORDER BY r.sort_order""", (food_id, ingredient_id))
    return [dict(r) for r in rows]


def candidates(conn: sqlite3.Connection, ingredient_id: int, *, source_key: str | None = None,
               q: str | None = None, top: int = 20) -> list[matching.Candidate]:
    """Ranked candidates, including records another ingredient holds: labelled with who holds
    them, because the answer is sometimes "it is linked to the wrong one"."""
    return matching.candidates(conn, ingredient_id=ingredient_id, source_key=source_key,
                               q=q, top=top, include_claimed=True)


# --- the link lifecycle ----------------------------------------------------------------


def _assert_linkable(conn, food_id: int, ingredient_id: int) -> None:
    if conn.execute("SELECT 1 FROM foods WHERE id = ?", (food_id,)).fetchone() is None:
        raise Refused(f"no record {food_id}")
    if conn.execute("SELECT 1 FROM ingredients WHERE id = ?", (ingredient_id,)).fetchone() is None:
        raise Refused(f"no ingredient {ingredient_id}")
    held = conn.execute("SELECT l.ingredient_id, ing.name FROM ingredient_foods l "
                        "JOIN ingredients ing ON ing.id = l.ingredient_id WHERE l.food_id = ?",
                        (food_id,)).fetchone()
    if held is not None:
        if held[0] == ingredient_id:
            raise Refused("this record is already linked to this ingredient")
        raise Refused(f"this record already backs {held[1]!r}. One record describes one food: "
                      f"unlink it there first.")


def _source_identity(conn, food_id: int) -> tuple[str, str]:
    row = conn.execute("SELECT s.key, f.source_food_id FROM foods f "
                       "JOIN sources s ON s.id = f.source_id WHERE f.id = ?", (food_id,)).fetchone()
    if row is None:
        raise Refused(f"no record {food_id}")
    return row[0], row[1]


def _insert_link(conn, food_id, ingredient_id, *, origin="manual", state="confirmed") -> None:
    """A new link goes behind the existing ones. Link priority only breaks ties between
    records of the same source; source priority decides which value wins."""
    priority = conn.execute(
        "SELECT coalesce(max(priority), 0) + 1 FROM ingredient_foods WHERE ingredient_id = ?",
        (ingredient_id,)).fetchone()[0]
    conn.execute("INSERT INTO ingredient_foods (ingredient_id, food_id, priority, origin, state, "
                 "decided_at) VALUES (?, ?, ?, ?, ?, ?)",
                 (ingredient_id, food_id, priority, origin, state, _now()))


def _delete_rejection(conn, food_id: int, ingredient_id: int) -> int:
    key, source_food_id = _source_identity(conn, food_id)
    return conn.execute("DELETE FROM match_decisions WHERE ingredient_id = ? AND source_key = ? "
                        "AND source_food_id = ?", (ingredient_id, key, source_food_id)).rowcount


def link_preview(conn: sqlite3.Connection, food_id: int, ingredient_id: int) -> dict:
    """What linking this record would change, by doing it and rolling back (resolution.py),
    plus how its numbers compare with the ingredient's current values."""
    _assert_linkable(conn, food_id, ingredient_id)
    delta = resolution.measure(conn, lambda c: _insert_link(c, food_id, ingredient_id),
                               lambda c: resolution.resolved(c, ingredient_id))
    delta["agreement"] = matching.agreement(conn, ingredient_id, food_id)
    return delta


def link_food(conn: sqlite3.Connection, food_id: int, ingredient_id: int) -> dict:
    """Attach a record by hand, so confirmed. A link made now supersedes an earlier
    rejection of the same record: the person changed their mind."""
    _assert_linkable(conn, food_id, ingredient_id)
    before = resolution.resolved(conn, ingredient_id)
    _insert_link(conn, food_id, ingredient_id)
    _delete_rejection(conn, food_id, ingredient_id)
    return resolution.delta(before, resolution.resolved(conn, ingredient_id))


def set_link_state(conn: sqlite3.Connection, food_id: int, state: str) -> dict:
    """Confirm a guess, or put a confirmed link back to guess. Values do not change."""
    if state not in LINK_STATES:
        raise Refused(f"unknown state {state!r}; to reject a link, unlink it")
    row = conn.execute("SELECT ingredient_id FROM ingredient_foods WHERE food_id = ?",
                       (food_id,)).fetchone()
    if row is None:
        raise Refused(f"record {food_id} is not linked to anything")
    conn.execute("UPDATE ingredient_foods SET state = ?, decided_at = ? WHERE food_id = ?",
                 (state, _now(), food_id))
    return {"food_id": food_id, "ingredient_id": row[0], "state": state}


def _reject(conn, source_key, source_food_id, ingredient_id, origin=None) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO match_decisions (ingredient_id, source_key, source_food_id, "
        "decision, origin, decided_at) VALUES (?, ?, ?, 'rejected', ?, ?)",
        (ingredient_id, source_key, source_food_id, origin, _now()))


def unlink_food(conn: sqlite3.Connection, food_id: int) -> dict:
    """Detach a record and record the rejection. Without it the record would be proposed
    again on the next search, and the next batch of guesses would link it again."""
    row = conn.execute("SELECT ingredient_id, origin FROM ingredient_foods WHERE food_id = ?",
                       (food_id,)).fetchone()
    if row is None:
        raise Refused(f"record {food_id} is not linked to anything")
    ingredient_id, origin = row
    before = resolution.resolved(conn, ingredient_id)
    conn.execute("DELETE FROM ingredient_foods WHERE food_id = ?", (food_id,))
    _reject(conn, *_source_identity(conn, food_id), ingredient_id, origin=origin)
    delta = resolution.delta(before, resolution.resolved(conn, ingredient_id))
    delta["ingredient_id"] = ingredient_id
    return delta


def reject_match(conn: sqlite3.Connection, food_id: int, ingredient_id: int) -> dict:
    """This record is not this ingredient: stop proposing it."""
    key, source_food_id = _source_identity(conn, food_id)
    if conn.execute("SELECT 1 FROM ingredient_foods WHERE food_id = ? AND ingredient_id = ?",
                    (food_id, ingredient_id)).fetchone():
        raise Refused("this record is linked to this ingredient; unlink it instead")
    _reject(conn, key, source_food_id, ingredient_id)
    return {"food_id": food_id, "ingredient_id": ingredient_id, "decision": "rejected"}


def unreject_match(conn: sqlite3.Connection, food_id: int, ingredient_id: int, *,
                   relink: bool = False) -> int:
    """Take a rejection back. With `relink` the record is linked again as a guess, which is
    what "restore" on a rejected link means. Returns the rejections removed."""
    key, source_food_id = _source_identity(conn, food_id)
    origin = conn.execute(
        "SELECT origin FROM match_decisions WHERE ingredient_id = ? AND source_key = ? "
        "AND source_food_id = ?", (ingredient_id, key, source_food_id)).fetchone()
    if relink:
        _assert_linkable(conn, food_id, ingredient_id)
    removed = _delete_rejection(conn, food_id, ingredient_id)
    if relink:
        _insert_link(conn, food_id, ingredient_id, state="guess",
                     origin=origin[0] if origin and origin[0] else "manual")
    return removed


def auto_link(conn: sqlite3.Connection, rows, *, origin: str = "llm") -> dict:
    """Link many records at once, always as guesses.

    `rows` are dicts with `ingredient_id`, `source_key` and `source_food_id`. A row that
    cannot be linked is skipped with the reason rather than failing the batch: unknown
    record, already linked, or rejected for that ingredient before. A person's rejection
    outlives any new guess.
    """
    linked, skipped = [], []
    for row in rows:
        found = conn.execute(
            "SELECT f.id FROM foods f JOIN sources s ON s.id = f.source_id "
            "WHERE s.key = ? AND f.source_food_id = ?",
            (row["source_key"], str(row["source_food_id"]))).fetchone()
        if found is None:
            skipped.append({**row, "reason": "no such record"})
            continue
        food_id = found[0]
        try:
            _assert_linkable(conn, food_id, row["ingredient_id"])
        except Refused as exc:
            skipped.append({**row, "reason": str(exc)})
            continue
        if conn.execute("SELECT 1 FROM match_decisions WHERE ingredient_id = ? AND source_key = ? "
                        "AND source_food_id = ?", (row["ingredient_id"], row["source_key"],
                                                   str(row["source_food_id"]))).fetchone():
            skipped.append({**row, "reason": "rejected for this ingredient before"})
            continue
        _insert_link(conn, food_id, row["ingredient_id"], origin=origin, state="guess")
        linked.append({"ingredient_id": row["ingredient_id"], "food_id": food_id})
    return {"linked": linked, "skipped": skipped}
