"""Create and open a project database (one SQLite file)."""

import sqlite3
from importlib import resources
from pathlib import Path

from nutrimap_registry_prototype import lexicon, lexicon_seed, nutrients, sources

SCHEMA_VERSION = 1


class DatabaseError(Exception):
    """The file is missing or was not created by this version."""


def connect(path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def schema_sql() -> str:
    package = resources.files("nutrimap_registry_prototype")
    text = package.joinpath("schema.sql").read_text(encoding="utf-8")
    # Keys come from our own constant, not from user input, so interpolating them is safe.
    keys = ", ".join(f"'{key}'" for key in nutrients.NEVER_TRULY_ZERO)
    return text.replace(":never_truly_zero:", keys)


def create(path) -> sqlite3.Connection:
    """Create a new, empty project with sources, nutrients and the lexicon seeded."""
    if path != ":memory:" and Path(path).exists():
        raise DatabaseError(f"{path} already exists")
    conn = connect(path)
    conn.executescript(schema_sql())
    conn.executemany(
        "INSERT INTO sources (key, name, priority, licence, citation, url) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        [(s.key, s.name, s.priority, s.licence, s.citation, s.url) for s in sources.ALL],
    )
    conn.executemany(
        "INSERT INTO nutrients (key, name, unit, infoods, sort_order) VALUES (?, ?, ?, ?, ?)",
        [(n.key, n.name, n.unit, n.infoods, i) for i, n in enumerate(nutrients.NUTRIENTS)],
    )
    conn.executemany("INSERT INTO food_terms (concept, lang, term) VALUES (?, ?, ?)",
                     lexicon.seed_rows(lexicon_seed.TERMS))
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    conn.commit()
    return conn


def open_existing(path) -> sqlite3.Connection:
    """Open a project created by create(); refuse anything else."""
    if not Path(path).exists():
        raise DatabaseError(f"{path} does not exist; build it with scripts/build_db.py")
    conn = connect(path)
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version != SCHEMA_VERSION:
        conn.close()
        raise DatabaseError(f"{path} has schema version {version}, expected {SCHEMA_VERSION}")
    return conn
