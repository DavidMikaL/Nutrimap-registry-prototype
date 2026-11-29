"""Tiny stand-ins for the real source files, written into a temp folder by the tests."""

import csv
import io
import zipfile

from nutrimap_registry_prototype import nutrients

# --- BLS -------------------------------------------------------------------------------

BLS_UNITS = {"ENERCC": "kcal", "VITAA": "µg", "FOLFD": "µg", "VITB12": "µg", "VITD": "µg",
             "ID": "µg", "CA": "mg", "FE": "mg", "MG": "mg", "K": "mg", "NA": "mg", "ZN": "mg",
             "THIA": "mg", "RIBF": "mg", "VITC": "mg", "VITE": "mg"}


def bls_codes():
    return sorted({code for n in nutrients.NUTRIENTS for code in n.bls})


def write_bls(path, rows):
    """rows: [(code, name_de, name_en, {component code: (value cell, origin)})]."""
    import openpyxl

    codes = bls_codes()
    header = ["BLS Code", "Lebensmittelbezeichnung", "Food name"]
    for code in codes:
        header += [f"{code} {code.title()} [{BLS_UNITS.get(code, 'g')}/100g]",
                   f"{code} Datenherkunft", f"{code} Referenz"]
    header.append("Hinweis")
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(header)
    for code, name_de, name_en, cells in rows:
        line = [code, name_de, name_en]
        for c in codes:
            value, origin = cells.get(c, (None, None))
            line += [value, origin, ""]
        line.append("")
        sheet.append(line)
    workbook.save(path)


# --- USDA ------------------------------------------------------------------------------

NUTRIENT_ROWS = [
    # id, name, unit, nbr
    ("1008", "Energy", "KCAL", "208"),
    ("2047", "Energy (Atwater General Factors)", "KCAL", "957"),
    ("1003", "Protein", "G", "203"),
    ("1087", "Calcium, Ca", "MG", "301"),
    ("1106", "Vitamin A, RAE", "UG", "320"),
    ("9999", "Something we do not track", "G", "999"),
]


def _csv(rows, header):
    out = io.StringIO()
    writer = csv.writer(out, quoting=csv.QUOTE_ALL)
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue()


def write_usda(path, foods, food_nutrients, folder="FoodData_Central_test_csv_2026-01-01"):
    """foods: [(fdc_id, data_type, description, category_id)];
    food_nutrients: [(fdc_id, nutrient_id, amount, data_points)]."""
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{folder}/food.csv", _csv(
            [(*f, "2026-01-01") for f in foods],
            ["fdc_id", "data_type", "description", "food_category_id", "publication_date"]))
        archive.writestr(f"{folder}/food_category.csv", _csv(
            [("9", "0900", "Fruits and Fruit Juices"), ("11", "1100", "Vegetables")],
            ["id", "code", "description"]))
        archive.writestr(f"{folder}/nutrient.csv", _csv(
            [(*n, "1") for n in NUTRIENT_ROWS],
            ["id", "name", "unit_name", "nutrient_nbr", "rank"]))
        archive.writestr(f"{folder}/food_nutrient.csv", _csv(
            [(str(i), fdc, nid, amount, points, "1", "", "", "", "", "")
             for i, (fdc, nid, amount, points) in enumerate(food_nutrients)],
            ["id", "fdc_id", "nutrient_id", "amount", "data_points", "derivation_id", "min",
             "max", "median", "footnote", "min_year_acquired"]))
