import pytest

from nutrimap_registry_prototype.readers import bls, usda_csv
from nutrimap_registry_prototype.records import (
    BELOW_DETECTION,
    TRACE,
    VALUE,
    classify_preparation,
    convert,
)
from tests import fixtures


@pytest.fixture
def bls_file(tmp_path):
    path = tmp_path / "bls.xlsx"
    fixtures.write_bls(path, [
        ("F110100", "Apfel roh", "Apple raw", {
            "WATER": (85.6, "Analyse"), "ENERCC": (54, "Analyse"),
            "CHO": (11.4, "Analyse"), "FIBT": (2.0, "Analyse"),
            "VITC": ("TR", "Spuren"), "VITD": ("<LOD", None), "CA": ("-", None),
        }),
        ("G620100", "Karotte gekocht", "Carrot cooked", {
            "CHO": (5.0, "Analyse"), "FIBT": (3.0, "Literatur"),
        }),
        ("X101000", "Apfelkuchen", "Apple pie", {"ENERCC": (250, "Rezeptberechnung")}),
    ])
    return path


def test_bls_reads_single_foods_and_skips_dishes(bls_file):
    records = {r.source_food_id: r for r in bls.read(bls_file)}
    assert set(records) == {"F110100", "G620100"}
    apple = records["F110100"]
    assert (apple.name, apple.name_en, apple.category) == ("Apfel roh", "Apple raw", "Fruit")
    assert apple.preparation == "raw"
    assert records["G620100"].preparation == "cooked"


def test_bls_values_kinds_and_missing(bls_file):
    apple = next(r for r in bls.read(bls_file) if r.source_food_id == "F110100")
    assert apple.values["water"].amount == 85.6
    assert apple.values["water"].origin == "Analyse"
    assert apple.values["vit_c"].kind == TRACE and apple.values["vit_c"].amount == 0.0
    assert apple.values["vit_d"].kind == BELOW_DETECTION
    assert "min_calcium" not in apple.values      # '-' means no value, not zero
    assert "protein" not in apple.values          # empty cell


def test_bls_carbs_are_a_sum_that_needs_every_part(bls_file):
    records = {r.source_food_id: r for r in bls.read(bls_file)}
    assert records["F110100"].values["carbs"].amount == pytest.approx(13.4)
    carrot = records["G620100"].values["carbs"]
    assert carrot.amount == pytest.approx(8.0) and carrot.kind == VALUE
    assert carrot.origin == "Formelberechnung"     # parts disagree on origin


def test_bls_rejects_a_workbook_without_our_columns(tmp_path):
    import openpyxl

    path = tmp_path / "bad.xlsx"
    workbook = openpyxl.Workbook()
    workbook.active.append(["BLS Code", "Lebensmittelbezeichnung", "Food name"])
    workbook.save(path)
    with pytest.raises(ValueError, match="no column"):
        list(bls.read(path))


@pytest.fixture
def usda_file(tmp_path):
    path = tmp_path / "foundation.zip"
    fixtures.write_usda(
        path,
        foods=[("100", "foundation_food", "Apples, raw, with skin", "9"),
               ("101", "foundation_food", "Carrots, boiled", "11"),
               ("200", "sample_food", "APPLE SAMPLE", "9")],
        food_nutrients=[
            ("100", "2047", "52", "3"),     # only the Atwater energy
            ("101", "1008", "35", "1"),
            ("101", "2047", "36", "1"),     # 208 is preferred over 957
            ("100", "1106", "3", ""),
            ("100", "1087", "", "1"),       # empty amount: no value
            ("100", "9999", "1", "1"),      # not tracked
            ("200", "1003", "9", "1"),      # sample, filtered out
        ])
    return path


def test_usda_filters_data_type(usda_file):
    ids = {r.source_food_id for r in usda_csv.read(usda_file, usda_csv.FOUNDATION)}
    assert ids == {"100", "101"}


def test_usda_values_preference_and_units(usda_file):
    records = {r.source_food_id: r for r in usda_csv.read(usda_file, usda_csv.FOUNDATION)}
    apple, carrot = records["100"], records["101"]
    assert apple.values["energy"].amount == 52 and apple.values["energy"].data_points == 3
    assert carrot.values["energy"].amount == 35
    assert apple.values["vit_a"].amount == 3       # UG -> µg, same unit
    assert set(apple.values) == {"energy", "vit_a"}
    assert apple.category == "Fruits and Fruit Juices"
    assert (apple.preparation, carrot.preparation) == ("raw", "cooked")


def test_convert():
    assert convert(1500, "mg", "g") == pytest.approx(1.5)
    assert convert(2, "UG", "µg") == 2
    with pytest.raises(ValueError):
        convert(1, "kJ", "kcal")


@pytest.mark.parametrize("name,expected", [
    ("Apfel roh", "raw"), ("Carrots, boiled", "cooked"), ("Peas, frozen", "frozen"),
    ("Beans, canned, cooked", None),   # two families: unknown rather than guessed
    ("Bread, whole wheat", None),
])
def test_classify_preparation(name, expected):
    assert classify_preparation(name) == expected
