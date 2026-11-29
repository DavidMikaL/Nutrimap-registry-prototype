"""The sources in a project: counts, their records, and switching a source on or off.

Every function takes `conn` and does not commit; the caller owns the transaction.
"""

import sqlite3

from nutrimap_registry_prototype import resolution
from nutrimap_registry_prototype.errors import Refused

FILTERS = ("all", "unclaimed", "linked", "rejected")


def list_sources(conn: sqlite3.Connection) -> list[dict]:
    """Every source with licence, citation and live counts, in priority order."""
    rows = conn.execute("""
        SELECT s.key, s.name, s.priority, s.enabled, s.licence, s.citation, s.url,
               count(f.id) AS records,
               count(l.food_id) AS linked,
               (SELECT count(*) FROM match_decisions d WHERE d.source_key = s.key) AS rejected
        FROM sources s
        LEFT JOIN foods f ON f.source_id = s.id
        LEFT JOIN ingredient_foods l ON l.food_id = f.id
        GROUP BY s.id
        ORDER BY s.priority""").fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["enabled"] = bool(item["enabled"])
        item["unclaimed"] = item["records"] - item["linked"]
        out.append(item)
    return out


def source_records(conn: sqlite3.Connection, source_key: str, *, which: str = "all",
                   q: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    """One page of a source's records: identity and who holds them, not their values."""
    if which not in FILTERS:
        raise Refused(f"unknown filter {which!r}, want one of {', '.join(FILTERS)}")
    where = ["s.key = :key"]
    params: dict = {"key": source_key}
    if which == "unclaimed":
        where.append("l.food_id IS NULL")
    elif which == "linked":
        where.append("l.food_id IS NOT NULL")
    elif which == "rejected":
        where.append("""EXISTS (SELECT 1 FROM match_decisions d
                        WHERE d.source_key = s.key AND d.source_food_id = f.source_food_id)""")
    if q and q.strip():
        params["q"] = f"%{q.strip()}%"
        where.append("(f.name LIKE :q OR f.name_en LIKE :q OR f.source_food_id LIKE :q)")
    # Only the fixed clauses above are joined in; values go through named parameters.
    clause = " AND ".join(where)
    base = f"""FROM foods f JOIN sources s ON s.id = f.source_id
               LEFT JOIN ingredient_foods l ON l.food_id = f.id
               LEFT JOIN ingredients ing ON ing.id = l.ingredient_id
               WHERE {clause}"""
    total = conn.execute(f"SELECT count(*) {base}", params).fetchone()[0]
    rows = conn.execute(f"""
        SELECT f.id, f.source_food_id, f.name, f.name_en, f.category, f.preparation,
               l.ingredient_id, l.state, ing.name AS ingredient_name,
               (SELECT count(*) FROM food_nutrients n WHERE n.food_id = f.id) AS known_nutrients
        {base}
        ORDER BY f.name COLLATE NOCASE, f.id LIMIT :limit OFFSET :offset""",
        {**params, "limit": limit, "offset": offset}).fetchall()
    return {"items": [dict(r) for r in rows], "total": total, "limit": limit,
            "offset": offset, "filter": which}


def _enabled(conn: sqlite3.Connection, key: str) -> bool:
    row = conn.execute("SELECT enabled FROM sources WHERE key = ?", (key,)).fetchone()
    if row is None:
        raise Refused(f"unknown source {key!r}")
    return bool(row[0])


def source_impact(conn: sqlite3.Connection, key: str) -> dict:
    """What flipping this source's switch would do to all resolved values, before anyone
    flips it. Only the counts: the full lists run to thousands of rows."""
    switching_to = not _enabled(conn, key)
    delta = resolution.measure(
        conn,
        lambda c: c.execute("UPDATE sources SET enabled = ? WHERE key = ?",
                            (int(switching_to), key)),
        resolution.resolved_all)
    return {"key": key, "switching_to": switching_to, "counts": delta["counts"]}


def set_source_enabled(conn: sqlite3.Connection, key: str, enabled: bool) -> dict:
    """Off, a source's records stop supplying values. Its links and their review states
    are kept, so switching it back on restores everything."""
    _enabled(conn, key)
    conn.execute("UPDATE sources SET enabled = ? WHERE key = ?", (int(bool(enabled)), key))
    return {"key": key, "enabled": bool(enabled)}
