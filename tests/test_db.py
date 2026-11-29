import sqlite3

import pytest

from nutrimap_registry_prototype import db, nutrients, sources


def test_sources_seeded_with_unique_priorities(conn):
    rows = conn.execute("SELECT key, priority, enabled FROM sources ORDER BY priority").fetchall()
    assert [r["key"] for r in rows] == [s.key for s in sources.ALL]
    assert all(r["enabled"] == 1 for r in rows)


def test_nutrients_seeded_in_order(conn):
    keys = [r[0] for r in conn.execute("SELECT key FROM nutrients ORDER BY sort_order")]
    assert keys == [n.key for n in nutrients.NUTRIENTS]


def test_nutrient_mappings_are_complete():
    for n in nutrients.NUTRIENTS:
        assert n.bls and n.usda and n.infoods, n.key
    assert set(nutrients.NEVER_TRULY_ZERO) <= set(nutrients.BY_KEY)


def test_never_truly_zero_is_written_into_the_view(conn):
    view = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'v_ingredient_nutrients'").fetchone()[0]
    assert ":never_truly_zero:" not in view
    for key in nutrients.NEVER_TRULY_ZERO:
        assert f"'{key}'" in view


def test_resolution_view_is_empty_without_links(conn):
    assert conn.execute("SELECT count(*) FROM v_ingredient_nutrients").fetchone()[0] == 0


def test_priority_must_be_unique(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE sources SET priority = 5 WHERE key = 'usda_foundation'")


def test_a_record_backs_at_most_one_ingredient(conn):
    conn.execute("INSERT INTO ingredients (id, name) VALUES (1, 'Apple'), (2, 'Pear')")
    conn.execute("INSERT INTO foods (id, source_id, source_food_id, name) "
                 "VALUES (1, 1, 'F110100', 'Apfel roh')")
    conn.execute("INSERT INTO ingredient_foods (ingredient_id, food_id) VALUES (1, 1)")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO ingredient_foods (ingredient_id, food_id) VALUES (2, 1)")


def test_create_refuses_existing_file(tmp_path):
    path = tmp_path / "p.db"
    db.create(path).close()
    with pytest.raises(db.DatabaseError):
        db.create(path)


def test_open_existing_checks_version(tmp_path):
    path = tmp_path / "p.db"
    with pytest.raises(db.DatabaseError):
        db.open_existing(path)
    db.create(path).close()
    db.open_existing(path).close()
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA user_version = 99")
    raw.close()
    with pytest.raises(db.DatabaseError):
        db.open_existing(path)
