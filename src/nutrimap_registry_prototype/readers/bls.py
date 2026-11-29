"""BLS 4.0 data workbook (BLS_4_0_Daten_2025_DE.xlsx).

One sheet, one header row, one row per food. After the three identity columns, every
component has three columns, found by the code in their header, never by position:

    <CODE> <name> [<unit>/100g] | <CODE> Datenherkunft | <CODE> Referenz

A value cell is a number, empty, '-' (no value), or a token for trace / below detection.
"""

import re
from collections.abc import Iterator
from pathlib import Path

from nutrimap_registry_prototype import nutrients
from nutrimap_registry_prototype.records import (
    BELOW_DETECTION,
    TRACE,
    VALUE,
    Record,
    Value,
    classify_preparation,
    convert,
    normalise_unit,
)

HEAD = ("BLS Code", "Lebensmittelbezeichnung", "Food name")
ORIGIN_SUFFIX = " Datenherkunft"
REFERENCE_SUFFIX = " Referenz"
NOTE_HEADER = "Hinweis"
VALUE_HEADER = re.compile(r"^(?P<code>\S+) (?P<name>.+) \[(?P<unit>[^\]/]+)/100 ?g\]$")

# Letter + six characters, the second of which may itself be a letter: M5B1600, X4A1000.
CODE = re.compile(r"^[A-Z][0-9A-Z]{6}$")
# Groups X and Y are dishes and menu components: recipes, not ingredients.
DISH_GROUPS = frozenset("XY")
# Inferred from the rows; the documentation gives only one example.
CATEGORIES = {
    "B": "Bread", "C": "Cereals and grain products", "D": "Biscuits, pastry and snacks",
    "E": "Eggs and pasta", "F": "Fruit", "G": "Vegetables", "H": "Legumes, sprouts and soy",
    "K": "Potatoes and starches", "M": "Dairy", "N": "Non-alcoholic beverages",
    "P": "Alcoholic beverages", "Q": "Oils and fats", "R": "Salt, vinegar and condiments",
    "S": "Sugar, honey and sweets", "T": "Fish", "U": "Meat", "V": "Game, poultry and offal",
    "W": "Sausages",
}
TOKENS = {"TR": TRACE, "<LOD": BELOW_DETECTION, "<LOQ": BELOW_DETECTION,
          "<LOD or <LOQ": BELOW_DETECTION}
NO_VALUE = "-"


def _text(raw) -> str:
    return "" if raw is None else str(raw).strip()


def read_layout(header) -> tuple[dict[str, int], dict[str, int], dict[str, str]]:
    """(value column, origin column, unit) per component code, from the header row."""
    header = [_text(h) for h in header]
    if tuple(header[:3]) != HEAD:
        raise ValueError(f"unexpected leading columns {header[:3]}, wanted {list(HEAD)}")
    value_col, origin_col, units = {}, {}, {}
    for i, cell in enumerate(header[3:], start=3):
        if not cell or cell == NOTE_HEADER or cell.endswith(REFERENCE_SUFFIX):
            continue
        if cell.endswith(ORIGIN_SUFFIX):
            origin_col[cell[:-len(ORIGIN_SUFFIX)]] = i
            continue
        match = VALUE_HEADER.match(cell)
        if not match:
            raise ValueError(f"column {i}: unrecognised header {cell!r}")
        value_col[match["code"]] = i
        units[match["code"]] = normalise_unit(match["unit"])
    needed = {code for n in nutrients.NUTRIENTS for code in n.bls}
    missing = sorted(needed - set(value_col))
    if missing:
        raise ValueError(f"workbook has no column for {missing}")
    return value_col, origin_col, units


def parse_cell(raw) -> tuple[float, str] | None:
    """(amount, kind) for a cell that holds a value; None for empty, '-' or free text."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int | float):
        return float(raw), VALUE
    text = _text(raw)
    if text in TOKENS:
        return 0.0, TOKENS[text]
    try:
        return float(text), VALUE
    except ValueError:
        return None


def to_values(row, value_col, origin_col, units) -> dict[str, Value]:
    """Our nutrients for one row. A summed nutrient needs every component, or it is left out:
    a sum over a missing part would look like a measured total."""
    values = {}
    for nutrient in nutrients.NUTRIENTS:
        parts = []
        for code in nutrient.bls:
            parsed = parse_cell(row[value_col[code]])
            if parsed is None:
                break
            amount, kind = parsed
            origin = _text(row[origin_col[code]]) if code in origin_col else ""
            parts.append((convert(amount, units[code], nutrient.unit), kind,
                          origin if origin not in ("", NO_VALUE) else None))
        else:
            kinds = {kind for _, kind, _ in parts}
            # A sum counts as a real value as soon as one part is; only all-token is a token.
            if VALUE in kinds:
                kind = VALUE
            elif BELOW_DETECTION in kinds:
                kind = BELOW_DETECTION
            else:
                kind = TRACE
            origins = {origin for _, _, origin in parts}
            values[nutrient.key] = Value(
                amount=sum(amount for amount, _, _ in parts),
                kind=kind,
                origin=origins.pop() if len(origins) == 1 else "Formelberechnung",
            )
    return values


def read(path: Path) -> Iterator[Record]:
    """Yield every single food in the workbook; dishes (groups X, Y) are skipped."""
    import openpyxl  # imported here so the rest of the package works without it

    workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        sheet = workbook.worksheets[0]
        rows = sheet.iter_rows(values_only=True)
        value_col, origin_col, units = read_layout(next(rows))
        for row in rows:
            code = _text(row[0])
            if not code:
                continue
            if not CODE.match(code):
                raise ValueError(f"malformed BLS code {code!r}")
            if code[0] in DISH_GROUPS:
                continue
            name_de = _text(row[1])
            yield Record(
                source_food_id=code,
                name=name_de,
                name_en=_text(row[2]) or None,
                category=CATEGORIES.get(code[0], f"BLS group {code[0]}"),
                preparation=classify_preparation(name_de),
                values=to_values(row, value_col, origin_col, units),
            )
    finally:
        workbook.close()
