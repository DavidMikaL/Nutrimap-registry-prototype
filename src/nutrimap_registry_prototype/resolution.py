"""Reading resolved values, and measuring what a change would do to them.

The rule that picks one value per ingredient and nutrient lives in one place: the view
`v_ingredient_nutrients` (schema.sql). Nothing here re-implements it. To find out what a
change would do, measure() makes the change inside a SAVEPOINT, reads the view, and rolls
the change back.
"""

import sqlite3
from collections.abc import Callable


def resolved(conn: sqlite3.Connection, ingredient_id: int) -> dict[str, tuple[float, int]]:
    """{nutrient_key: (amount, food_id that supplied it)}."""
    return {r[0]: (r[1], r[2]) for r in conn.execute(
        "SELECT nutrient_key, amount, food_id FROM v_ingredient_nutrients WHERE ingredient_id = ?",
        (ingredient_id,))}


def resolved_all(conn: sqlite3.Connection) -> dict[tuple[int, str], tuple[float, int]]:
    return {(r[0], r[1]): (r[2], r[3]) for r in conn.execute(
        "SELECT ingredient_id, nutrient_key, amount, food_id FROM v_ingredient_nutrients")}


def delta(before: dict, after: dict) -> dict:
    """What changed between two reads. Keys are nutrient keys or (ingredient, nutrient).

    `changed` is a different amount; `resourced` the same amount from another record, which
    matters for provenance but not for numbers.
    """
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    common = set(before) & set(after)
    changed = sorted(k for k in common if before[k][0] != after[k][0])
    resourced = sorted(k for k in common
                       if before[k][0] == after[k][0] and before[k][1] != after[k][1])
    return {
        "added": [_row(k, None, after[k]) for k in added],
        "removed": [_row(k, before[k], None) for k in removed],
        "changed": [_row(k, before[k], after[k]) for k in changed],
        "counts": {"added": len(added), "removed": len(removed), "changed": len(changed),
                   "resourced": len(resourced), "before": len(before), "after": len(after)},
    }


def _row(key, before, after) -> dict:
    row = {"nutrient_key": key if isinstance(key, str) else key[1]}
    if not isinstance(key, str):
        row["ingredient_id"] = key[0]
    row["before"] = before[0] if before else None
    row["after"] = after[0] if after else None
    row["food_id"] = (after or before)[1]
    return row


def measure(conn: sqlite3.Connection, change: Callable[[sqlite3.Connection], None],
            read: Callable[[sqlite3.Connection], dict]) -> dict:
    """delta(read before, read after `change`), with `change` rolled back afterwards.

    A SAVEPOINT rather than a transaction, so it nests inside whatever the caller has open.
    """
    before = read(conn)
    conn.execute("SAVEPOINT measure")
    try:
        change(conn)
        after = read(conn)
    finally:
        conn.execute("ROLLBACK TO measure")
        conn.execute("RELEASE measure")
    return delta(before, after)
