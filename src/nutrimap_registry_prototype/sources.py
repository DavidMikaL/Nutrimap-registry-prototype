"""The sources this project can import, with licence and citation.

A source is a fact about the outside world, not user data, so the list lives in code.
The database copies it on creation; after that the database is authoritative for
`priority` and `enabled`, because the user may reorder or switch sources off.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    priority: int  # lower wins when several linked records report the same nutrient
    licence: str
    citation: str
    url: str
    # Categories that stay in the database but are never proposed as candidates. USDA
    # publishes restaurant meals and baby food next to raw ingredients; proposing them for
    # an ingredient wastes the one expensive thing here, a person's attention.
    hidden_categories: tuple[str, ...] = ()


USDA_HIDDEN = ("Restaurant Foods", "Fast Foods", "Baby Foods", "Meals, Entrees, and Side Dishes")


BLS = Source(
    key="bls_4_0",
    name="Bundeslebensmittelschlüssel 4.0",
    priority=5,
    licence="CC BY 4.0",
    citation=("Max Rubner-Institut (2025): Bundeslebensmittelschlüssel (BLS), Version 4.0 - "
              "Deutsche Nährstoffdatenbank. Karlsruhe. DOI: 10.25826/Data20251217-134202-0"),
    url="https://blsdb.de/",
)

USDA_FOUNDATION = Source(
    key="usda_foundation",
    name="USDA FoodData Central - Foundation Foods",
    priority=10,
    licence="Public domain (CC0 1.0)",
    citation=("U.S. Department of Agriculture, Agricultural Research Service. FoodData "
              "Central: Foundation Foods. fdc.nal.usda.gov"),
    url="https://fdc.nal.usda.gov/",
    hidden_categories=USDA_HIDDEN,
)

USDA_SR_LEGACY = Source(
    key="usda_sr_legacy",
    name="USDA FoodData Central - SR Legacy",
    priority=20,
    licence="Public domain (CC0 1.0)",
    citation=("U.S. Department of Agriculture, Agricultural Research Service. FoodData "
              "Central: SR Legacy. fdc.nal.usda.gov"),
    url="https://fdc.nal.usda.gov/",
    hidden_categories=USDA_HIDDEN,
)

ALL = (BLS, USDA_FOUNDATION, USDA_SR_LEGACY)
