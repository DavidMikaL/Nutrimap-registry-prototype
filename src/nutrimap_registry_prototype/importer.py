"""Write a reader's records into the project database.

A record is matched by (source, source_food_id), so importing the same source again
updates rows in place: food ids stay the same and existing links keep working.
"""

import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from nutrimap_registry_prototype.records import Record

log = logging.getLogger(__name__)


@dataclass
class ImportResult:
    source_key: str
    inserted: int = 0
    updated: int = 0
    values: int = 0
    # Records already in the database that this import did not contain. They are kept,
    # because a link may point at them; the count tells the user to look.
    missing_from_file: int = 0


def import_records(conn: sqlite3.Connection, source_key: str,
                   records: Iterable[Record]) -> ImportResult:
    """Insert or update every record of one source, in one transaction."""
    row = conn.execute("SELECT id FROM sources WHERE key = ?", (source_key,)).fetchone()
    if row is None:
        raise ValueError(f"unknown source {source_key!r}")
    source_id = row[0]
    result = ImportResult(source_key)
    seen = set()
    with conn:
        for record in records:
            seen.add(record.source_food_id)
            existing = conn.execute(
                "SELECT id FROM foods WHERE source_id = ? AND source_food_id = ?",
                (source_id, record.source_food_id),
            ).fetchone()
            fields = (record.name, record.name_en, record.category, record.preparation)
            if existing is None:
                food_id = conn.execute(
                    "INSERT INTO foods (name, name_en, category, preparation, source_id, "
                    "source_food_id) VALUES (?, ?, ?, ?, ?, ?)",
                    (*fields, source_id, record.source_food_id),
                ).lastrowid
                result.inserted += 1
            else:
                food_id = existing[0]
                conn.execute(
                    "UPDATE foods SET name = ?, name_en = ?, category = ?, preparation = ? "
                    "WHERE id = ?", (*fields, food_id))
                conn.execute("DELETE FROM food_nutrients WHERE food_id = ?", (food_id,))
                result.updated += 1
            conn.executemany(
                "INSERT INTO food_nutrients (food_id, nutrient_key, amount, value_kind, "
                "data_points, origin) VALUES (?, ?, ?, ?, ?, ?)",
                [(food_id, key, v.amount, v.kind, v.data_points, v.origin)
                 for key, v in record.values.items()],
            )
            result.values += len(record.values)
        stored = {r[0] for r in conn.execute(
            "SELECT source_food_id FROM foods WHERE source_id = ?", (source_id,))}
        result.missing_from_file = len(stored - seen)
    log.info("%s: %d new, %d updated, %d values, %d no longer in the file",
             source_key, result.inserted, result.updated, result.values,
             result.missing_from_file)
    return result
