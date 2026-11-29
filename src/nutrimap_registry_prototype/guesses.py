"""Import proposed links from a CSV, always as unconfirmed guesses.

Columns: ingredient_name, preparation, source_key, source_food_id. An ingredient that does
not exist yet is created. Every link lands with state 'guess' and origin 'llm', whatever the
file says, so nothing reaches 'confirmed' without a person pressing the button.
"""

import csv
import sqlite3
from pathlib import Path

from nutrimap_registry_prototype import links

COLUMNS = ("ingredient_name", "preparation", "source_key", "source_food_id")


def read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path} lacks columns {missing}")
        return [{c: (row[c] or "").strip() for c in COLUMNS} for row in reader]


def _ingredient(conn: sqlite3.Connection, name: str, preparation: str | None) -> int:
    row = conn.execute("SELECT id FROM ingredients WHERE lower(name) = lower(?) "
                       "AND preparation IS ?", (name, preparation)).fetchone()
    return row[0] if row else links.create_ingredient(conn, name, preparation)


def import_guesses(conn: sqlite3.Connection, rows: list[dict]) -> dict:
    """Create missing ingredients and link the records as guesses. The caller commits."""
    created_before = conn.execute("SELECT count(*) FROM ingredients").fetchone()[0]
    batch = []
    for row in rows:
        preparation = row["preparation"] or None
        batch.append({
            "ingredient_id": _ingredient(conn, row["ingredient_name"], preparation),
            "source_key": row["source_key"],
            "source_food_id": row["source_food_id"],
        })
    result = links.auto_link(conn, batch, origin="llm")
    result["ingredients_created"] = (
        conn.execute("SELECT count(*) FROM ingredients").fetchone()[0] - created_before)
    return result
