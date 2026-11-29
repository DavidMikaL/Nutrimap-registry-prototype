"""USDA FoodData Central CSV downloads (Foundation Foods, SR Legacy), read straight from
the zip. Only the four tables we need are opened: food, food_category, nutrient and
food_nutrient. Foundation's food.csv also lists its samples; `data_type` filters them out.
"""

import csv
import io
import zipfile
from collections.abc import Iterator
from pathlib import Path

from nutrimap_registry_prototype import nutrients
from nutrimap_registry_prototype.records import Record, Value, classify_preparation, convert

FOUNDATION = "foundation_food"
SR_LEGACY = "sr_legacy_food"


def _table(archive: zipfile.ZipFile, name: str) -> Iterator[dict]:
    """Rows of `<folder>/<name>.csv`; the folder name carries the release date."""
    matches = [n for n in archive.namelist() if n.endswith("/" + name) or n == name]
    if len(matches) != 1:
        raise ValueError(f"expected one {name} in {archive.filename}, found {matches}")
    with archive.open(matches[0]) as raw:
        yield from csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8"))


def _wanted_nutrient_ids(archive) -> dict[str, tuple[str, str, int]]:
    """nutrient_id -> (our key, unit, preference). Lower preference wins for one key."""
    by_nbr = {}
    for n in nutrients.NUTRIENTS:
        for rank, nbr in enumerate(n.usda):
            by_nbr[nbr] = (n.key, rank)
    wanted = {}
    for row in _table(archive, "nutrient.csv"):
        if row["nutrient_nbr"] in by_nbr:
            key, rank = by_nbr[row["nutrient_nbr"]]
            wanted[row["id"]] = (key, row["unit_name"], rank)
    return wanted


def read(path: Path, data_type: str) -> Iterator[Record]:
    """Yield the foods of one data type with our nutrients, in our units."""
    with zipfile.ZipFile(path) as archive:
        categories = {r["id"]: r["description"] for r in _table(archive, "food_category.csv")}
        foods = {r["fdc_id"]: r for r in _table(archive, "food.csv")
                 if r["data_type"] == data_type}
        wanted = _wanted_nutrient_ids(archive)

        # fdc_id -> key -> (preference, Value)
        values: dict[str, dict[str, tuple[int, Value]]] = {}
        for row in _table(archive, "food_nutrient.csv"):
            if row["fdc_id"] not in foods or row["nutrient_id"] not in wanted:
                continue
            if row["amount"] == "":
                continue
            key, unit, rank = wanted[row["nutrient_id"]]
            current = values.setdefault(row["fdc_id"], {}).get(key)
            if current is not None and current[0] <= rank:
                continue
            amount = convert(float(row["amount"]), unit, nutrients.BY_KEY[key].unit)
            points = int(row["data_points"]) if row["data_points"] else None
            values[row["fdc_id"]][key] = (rank, Value(amount, data_points=points))

    for fdc_id, food in foods.items():
        name = food["description"].strip()
        yield Record(
            source_food_id=fdc_id,
            name=name,
            name_en=name,
            category=categories.get(food["food_category_id"]),
            preparation=classify_preparation(name),
            values={key: value for key, (_, value) in values.get(fdc_id, {}).items()},
        )
