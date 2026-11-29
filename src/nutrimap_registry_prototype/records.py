"""What a reader hands to the importer: records with values already in our units."""

import re
from dataclasses import dataclass, field

VALUE = "value"
TRACE = "trace"
BELOW_DETECTION = "below_detection"


@dataclass(frozen=True)
class Value:
    amount: float
    kind: str = VALUE              # VALUE, TRACE or BELOW_DETECTION
    data_points: int | None = None
    origin: str | None = None      # the source's own label, e.g. BLS "Analyse"


@dataclass
class Record:
    source_food_id: str
    name: str                      # as the source writes it
    name_en: str | None
    category: str | None
    preparation: str | None
    values: dict[str, Value] = field(default_factory=dict)


# --- units -----------------------------------------------------------------------------

_MASS = {"g": 1.0, "mg": 1e-3, "µg": 1e-6}


def normalise_unit(unit: str) -> str:
    """'UG', 'μg' and 'µg' all mean micrograms; sources spell it all three ways."""
    text = (unit or "").strip().replace("μ", "µ").lower()
    return {"ug": "µg", "µg": "µg"}.get(text, text)


def convert(amount: float, unit: str, target: str) -> float:
    """Rescale between g, mg and µg. Anything else must already match, or it is an error:
    a silent factor of 1000 is the mistake this guards against."""
    unit, target = normalise_unit(unit), normalise_unit(target)
    if unit == target:
        return amount
    if unit in _MASS and target in _MASS:
        return amount * _MASS[unit] / _MASS[target]
    raise ValueError(f"cannot convert {unit} to {target}")


# --- preparation from the name ---------------------------------------------------------

# A name gets a preparation only when exactly one family matches; "raw or cooked" stays
# unknown rather than guessed.
PREPARATION_WORDS = {
    "raw": ("raw", "uncooked", "roh"),
    "cooked": ("cooked", "boiled", "steamed", "baked", "roasted", "fried", "braised",
               "grilled", "broiled", "blanched", "toasted",
               "gekocht", "gegart", "gedünstet", "gebraten", "gegrillt", "gebacken",
               "frittiert", "geschmort", "blanchiert"),
    "dried": ("dried", "dehydrated", "sun-dried", "getrocknet"),
    "canned": ("canned", "tinned", "konserve"),
    "frozen": ("frozen", "tiefgefroren"),
}


def classify_preparation(name: str) -> str | None:
    words = {w.strip(".;:") for w in re.split(r"[\s,/()]+", (name or "").lower()) if w}
    hits = [family for family, terms in PREPARATION_WORDS.items()
            if any(term in words for term in terms)]
    return hits[0] if len(hits) == 1 else None
