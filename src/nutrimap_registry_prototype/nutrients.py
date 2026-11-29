"""The nutrients this project tracks, and where each source reports them.

Deliberately a short list. Every entry is a mapping someone has to check against the
source's documentation, so the list only grows when a nutrient is actually needed.

- `bls`: BLS 4.0 component codes. Several codes are summed, and all must be present.
- `usda`: FoodData Central `nutrient_nbr` values in order of preference. The first one a
  food reports wins; Foundation Foods often report energy only via the Atwater factors.
  All numbers were checked against nutrient.csv of Foundation 2026-10 and SR Legacy 2018-04.
- `infoods`: the FAO/INFOODS tagname, kept so data can be exchanged without our keys.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Nutrient:
    key: str
    name: str
    unit: str
    bls: tuple[str, ...]
    usda: tuple[str, ...]
    infoods: str


NUTRIENTS = (
    Nutrient("water", "Water", "g", ("WATER",), ("255",), "WATER"),
    # Where Foundation Foods report no 208, the general Atwater factors (957) come first:
    # BLS computes energy with general factors too, so the two stay comparable.
    Nutrient("energy", "Energy", "kcal", ("ENERCC",), ("208", "957", "958"), "ENERC"),
    Nutrient("protein", "Protein", "g", ("PROT625",), ("203",), "PROCNT"),
    Nutrient("fat", "Fat", "g", ("FAT",), ("204",), "FAT"),
    # USDA reports carbohydrate by difference, which includes fibre. BLS reports available
    # carbohydrate, so fibre is added to make the two comparable.
    Nutrient("carbs", "Carbohydrate (by difference)", "g", ("CHO", "FIBT"), ("205",), "CHOCDF"),
    Nutrient("sugar", "Sugars, total", "g", ("SUGAR",), ("269",), "SUGAR"),
    Nutrient("fiber", "Fibre, total", "g", ("FIBT",), ("291",), "FIBTG"),
    Nutrient("min_calcium", "Calcium", "mg", ("CA",), ("301",), "CA"),
    Nutrient("min_iron", "Iron", "mg", ("FE",), ("303",), "FE"),
    Nutrient("min_magnesium", "Magnesium", "mg", ("MG",), ("304",), "MG"),
    Nutrient("min_potassium", "Potassium", "mg", ("K",), ("306",), "K"),
    Nutrient("min_sodium", "Sodium", "mg", ("NA",), ("307",), "NA"),
    Nutrient("min_zinc", "Zinc", "mg", ("ZN",), ("309",), "ZN"),
    Nutrient("min_iodine", "Iodine", "µg", ("ID",), ("314",), "ID"),
    Nutrient("vit_a", "Vitamin A (RAE)", "µg", ("VITAA",), ("320",), "VITA_RAE"),
    Nutrient("vit_b1", "Thiamin", "mg", ("THIA",), ("404",), "THIA"),
    Nutrient("vit_b2", "Riboflavin", "mg", ("RIBF",), ("405",), "RIBF"),
    Nutrient("vit_b9", "Folate", "µg", ("FOLFD",), ("417",), "FOL"),
    Nutrient("vit_b12", "Vitamin B12", "µg", ("VITB12",), ("418",), "VITB12"),
    Nutrient("vit_c", "Vitamin C", "mg", ("VITC",), ("401",), "VITC"),
    Nutrient("vit_d", "Vitamin D", "µg", ("VITD",), ("328",), "VITD"),
    Nutrient("vit_e", "Vitamin E", "mg", ("VITE",), ("323",), "VITE"),
)

BY_KEY = {n.key: n for n in NUTRIENTS}

# No whole food is free of these, so a reported 0.0 means "below detection" rather than
# "none". Resolution lets such a value lose to any real measurement.
NEVER_TRULY_ZERO = ("min_calcium", "min_iron", "min_magnesium", "min_potassium")
