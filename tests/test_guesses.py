import csv

import pytest

from nutrimap_registry_prototype import guesses
from tests.helpers import food


def write(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(guesses.COLUMNS)
        writer.writerows(rows)
    return path


def test_guesses_create_ingredients_and_are_never_confirmed(conn, tmp_path):
    food(conn, "bls_4_0", "F110100", "Apfel roh", "Apple raw")
    food(conn, "usda_sr_legacy", "9003", "Apples, raw, with skin")
    path = write(tmp_path / "g.csv", [
        ("Apple", "raw", "bls_4_0", "F110100"),
        ("Apple", "raw", "usda_sr_legacy", "9003"),
        ("Pear", "", "bls_4_0", "F999999"),       # unknown record
    ])
    result = guesses.import_guesses(conn, guesses.read(path))
    assert len(result["linked"]) == 2 and result["ingredients_created"] == 2
    assert [s["reason"] for s in result["skipped"]] == ["no such record"]
    states = conn.execute("SELECT DISTINCT state, origin FROM ingredient_foods").fetchall()
    assert [tuple(s) for s in states] == [("guess", "llm")]


def test_importing_twice_links_nothing_new(conn, tmp_path):
    food(conn, "bls_4_0", "F110100", "Apfel roh")
    path = write(tmp_path / "g.csv", [("Apple", "raw", "bls_4_0", "F110100")])
    guesses.import_guesses(conn, guesses.read(path))
    again = guesses.import_guesses(conn, guesses.read(path))
    assert again["linked"] == [] and again["ingredients_created"] == 0


def test_a_file_without_the_columns_is_refused(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("name,code\nApple,F1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="lacks columns"):
        guesses.read(path)
