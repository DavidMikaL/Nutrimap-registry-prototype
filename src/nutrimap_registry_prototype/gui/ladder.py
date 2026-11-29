"""One block per source for the selected ingredient: its linked records with state and fit,
its rejected records, and a button to search that source for candidates."""

from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from nutrimap_registry_prototype.gui.common import (
    BAD,
    GOOD,
    MUTED,
    ORIGIN_LABEL,
    STATE_COLOUR,
    STATUS_COLOUR,
    UNSURE,
    VERDICT_COLOUR,
    label,
    names,
    span,
)


@dataclass
class Actions:
    """What the buttons in a rung do. The tab owns the database; the rung only calls back."""
    search_source: Callable[[str], None]
    set_state: Callable[[int, str], None]
    reject: Callable[[int], None]
    restore: Callable[[int], None]


def _button(text: str, tooltip: str, on_click) -> QToolButton:
    button = QToolButton()
    button.setText(text)
    button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(lambda _checked=False: on_click())
    return button


def build_rung(rung: dict, wanted_status: str | None, actions: Actions) -> QWidget:
    row = QWidget()
    row.setObjectName("rung")
    row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    layout = QVBoxLayout(row)
    layout.setContentsMargins(8, 6, 8, 6)
    layout.setSpacing(4)

    chooser = QToolButton()
    chooser.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    chooser.setArrowType(Qt.ArrowType.RightArrow)
    chooser.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    chooser.setText(f"{rung['source_name']}  ·  priority {rung['priority']}"
                    + ("" if rung["enabled"] else "  ·  switched off"))
    chooser.setToolTip("Search this source for a record to link")
    chooser.setEnabled(rung["enabled"])
    chooser.clicked.connect(lambda _c=False, key=rung["source_key"]: actions.search_source(key))
    layout.addWidget(chooser)

    for record in rung["records"]:
        layout.addLayout(_link_block(record, wanted_status, actions))
    for rejected in rung["rejected"]:
        layout.addLayout(_rejected_row(rejected, actions))
    if not rung["records"]:
        text = ("switched off on the Sources tab" if not rung["enabled"]
                else "not linked — click the source to search it")
        layout.addWidget(label(text, colour=MUTED))
    return row


def _link_block(record: dict, wanted_status: str | None, actions: Actions) -> QVBoxLayout:
    block = QVBoxLayout()
    block.setSpacing(2)
    top = QHBoxLayout()
    top.setSpacing(8)
    top.addWidget(label(names(record["name"], record["name_en"])), 1)
    top.addWidget(label(record["state"], colour=STATE_COLOUR[record["state"]], wrap=False))
    origin = label(ORIGIN_LABEL.get(record["origin"], record["origin"]), colour=MUTED, wrap=False)
    origin.setToolTip("Who made this link")
    top.addWidget(origin)
    wins = label(f"wins {record['wins']}", colour=MUTED, wrap=False)
    wins.setToolTip("How many of this ingredient's values come from this record")
    top.addWidget(wins)
    block.addLayout(top)

    quality = record["quality"]
    if quality is not None:
        text_colour = GOOD if quality.text >= 0.75 else UNSURE if quality.text >= 0.4 else BAD
        status_colour = BAD if quality.better_fit else STATUS_COLOUR[quality.status]
        line = label(" &nbsp;·&nbsp; ".join((
            span(f"name fit {round(quality.text * 100)} %", text_colour),
            span(quality.agreement.summary(), VERDICT_COLOUR[quality.agreement.verdict]),
            span(quality.status_summary(wanted_status), status_colour),
        )))
        line.setTextFormat(Qt.TextFormat.RichText)
        line.setToolTip("Name, numbers and status against this ingredient. The numbers are "
                        "compared with its BLS and confirmed records, never with the record "
                        "itself.")
        block.addWidget(line)

    buttons = QHBoxLayout()
    food_id = record["id"]
    if record["state"] == "guess":
        buttons.addWidget(_button("Confirm", "A person has checked this link",
                                  lambda: actions.set_state(food_id, "confirmed")))
    else:
        buttons.addWidget(_button("Back to guess", "Mark it as unchecked again",
                                  lambda: actions.set_state(food_id, "guess")))
    buttons.addWidget(_button("Reject", "Unlink it and never propose it here again",
                              lambda: actions.reject(food_id)))
    buttons.addStretch(1)
    block.addLayout(buttons)
    return block


def _rejected_row(rejected: dict, actions: Actions) -> QHBoxLayout:
    row = QHBoxLayout()
    row.setSpacing(8)
    title = names(rejected["name"], rejected["name_en"]) if rejected["name"] else \
        rejected["source_food_id"]
    row.addWidget(label(title, colour=MUTED), 1)
    row.addWidget(label("rejected", colour=STATE_COLOUR["rejected"], wrap=False))
    row.addWidget(label(ORIGIN_LABEL.get(rejected["origin"], ""), colour=MUTED, wrap=False))
    food_id = rejected["food_id"]
    restore = _button("Restore", "Link it again as a guess", lambda: actions.restore(food_id))
    # gone from the source file, or meanwhile linked to another ingredient
    restore.setEnabled(food_id is not None and not rejected["held_by"])
    row.addWidget(restore)
    return row
