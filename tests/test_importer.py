from nutrimap_registry_prototype import importer
from nutrimap_registry_prototype.records import TRACE, Record, Value


def apple(amount=52.0):
    return Record("100", "Apples, raw", "Apples, raw", "Fruit", "raw", {
        "energy": Value(amount, data_points=3),
        "vit_c": Value(0.0, kind=TRACE, origin="Spuren"),
    })


def test_import_inserts_records_and_values(conn):
    result = importer.import_records(conn, "usda_foundation", [apple()])
    assert (result.inserted, result.updated, result.values) == (1, 0, 2)
    row = conn.execute("SELECT * FROM food_nutrients WHERE nutrient_key = 'vit_c'").fetchone()
    assert (row["amount"], row["value_kind"], row["origin"]) == (0.0, "trace", "Spuren")


def test_reimport_updates_in_place_and_keeps_links(conn):
    importer.import_records(conn, "usda_foundation", [apple()])
    food_id = conn.execute("SELECT id FROM foods").fetchone()[0]
    conn.execute("INSERT INTO ingredients (id, name) VALUES (1, 'Apple')")
    conn.execute("INSERT INTO ingredient_foods (ingredient_id, food_id) VALUES (1, ?)", (food_id,))
    conn.commit()

    result = importer.import_records(conn, "usda_foundation", [apple(amount=55.0)])
    assert (result.inserted, result.updated) == (0, 1)
    assert conn.execute("SELECT id FROM foods").fetchone()[0] == food_id
    assert conn.execute("SELECT count(*) FROM ingredient_foods").fetchone()[0] == 1
    energy = conn.execute(
        "SELECT amount FROM food_nutrients WHERE nutrient_key = 'energy'").fetchone()[0]
    assert energy == 55.0


def test_records_missing_from_a_new_file_are_counted_not_deleted(conn):
    importer.import_records(conn, "usda_foundation", [apple()])
    result = importer.import_records(conn, "usda_foundation", [])
    assert result.missing_from_file == 1
    assert conn.execute("SELECT count(*) FROM foods").fetchone()[0] == 1


def test_same_id_in_two_sources_is_two_records(conn):
    importer.import_records(conn, "usda_foundation", [apple()])
    importer.import_records(conn, "usda_sr_legacy", [apple()])
    assert conn.execute("SELECT count(*) FROM foods").fetchone()[0] == 2
