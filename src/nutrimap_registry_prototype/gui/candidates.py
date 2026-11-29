"""The records of one source that could be linked to the selected ingredient, with a preview
of what linking one would change. Reads through nutrimap_registry_prototype.links;
the tab does the writes."""

import sqlite3
from collections.abc import Callable

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from nutrimap_registry_prototype import links
from nutrimap_registry_prototype.errors import Refused
from nutrimap_registry_prototype.gui.common import (
    GOOD,
    MUTED,
    VERDICT_COLOUR,
    clear_layout,
    label,
    names,
)
from nutrimap_registry_prototype.matching import Candidate

DEBOUNCE_MS = 250
PREVIEW_ROWS = 8


class CandidatePanel(QWidget):
    def __init__(self, conn: sqlite3.Connection, on_link: Callable[[Candidate], None],
                 on_reject: Callable[[Candidate], None], parent=None):
        super().__init__(parent)
        self._conn = conn
        self._ingredient_id = None
        self._source_key = None
        self._source_name = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.title = label("Pick a source", name="header")
        layout.addWidget(self.title)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search this source, German or English…")
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self.reload)
        self.search.textEdited.connect(lambda _t: self._timer.start())
        layout.addWidget(self.search)

        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(self._on_selected)
        layout.addWidget(self.list, 1)

        self.agreement = label()
        self.delta = label()
        layout.addWidget(self.agreement)
        layout.addWidget(self.delta)
        self._grid = QGridLayout()
        self._grid.setHorizontalSpacing(12)
        layout.addLayout(self._grid)

        buttons = QHBoxLayout()
        self.link_button = QPushButton("Link")
        self.link_button.setToolTip("Link this record as confirmed")
        self.link_button.clicked.connect(lambda: self._fire(on_link))
        self.reject_button = QPushButton("Never propose")
        self.reject_button.setToolTip("Stop proposing this record for this ingredient")
        self.reject_button.clicked.connect(lambda: self._fire(on_reject))
        for button in (self.link_button, self.reject_button):
            button.setEnabled(False)
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

    def show_source(self, ingredient_id: int, source_key: str, source_name: str) -> None:
        self._ingredient_id, self._source_key, self._source_name = (
            ingredient_id, source_key, source_name)
        self.title.setText(f"Candidates in {source_name}")
        self.search.clear()
        self.reload()

    def reset(self, title: str = "Pick a source") -> None:
        self._ingredient_id = self._source_key = None
        self.title.setText(title)
        self.search.clear()
        self.list.clear()
        self._clear_preview()

    def reload(self) -> None:
        if self._ingredient_id is None or self._source_key is None:
            return
        found = links.candidates(self._conn, self._ingredient_id, source_key=self._source_key,
                                 q=self.search.text().strip() or None)
        self.list.blockSignals(True)
        self.list.clear()
        for candidate in found:
            self.list.addItem(self._item(candidate))
        self.list.blockSignals(False)
        self._clear_preview()
        if found:
            self.list.setCurrentRow(0)
        else:
            self.delta.setText("Nothing in this source matches. Try another name.")

    @staticmethod
    def _item(candidate: Candidate) -> QListWidgetItem:
        details = [candidate.preparation or "no stated preparation",
                   "full name match" if candidate.full else "partial match"]
        if not candidate.preparation_agrees:
            details[0] += " (other status)"
        if candidate.agreement:
            details.append(candidate.agreement.summary())
        if candidate.claimed_by:
            details.append(f"linked to {candidate.claimed_by_name}")
        item = QListWidgetItem(f"{names(candidate.name, candidate.name_en)}\n"
                               + " · ".join(details))
        item.setData(Qt.ItemDataRole.UserRole, candidate)
        return item

    def current(self) -> Candidate | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _fire(self, callback) -> None:
        candidate = self.current()
        if candidate is not None:
            callback(candidate)

    def _clear_preview(self) -> None:
        self.agreement.setText("")
        self.delta.setText("")
        clear_layout(self._grid)
        self.link_button.setEnabled(False)
        self.reject_button.setEnabled(False)

    def _on_selected(self, current, _previous) -> None:
        self._clear_preview()
        if current is None:
            return
        candidate: Candidate = current.data(Qt.ItemDataRole.UserRole)
        self.reject_button.setEnabled(True)
        if candidate.agreement:
            self.agreement.setText(candidate.agreement.summary())
            self.agreement.setStyleSheet(
                f"color: {VERDICT_COLOUR[candidate.agreement.verdict]};")
        if candidate.claimed_by:
            self.delta.setText(f"Linked to {candidate.claimed_by_name}. Reject it there "
                               f"before linking it here.")
            return
        self.link_button.setEnabled(True)
        self._show_delta(candidate.food_id)

    def _show_delta(self, food_id: int) -> None:
        """What linking would change, measured by the library rather than guessed here."""
        try:
            preview = links.link_preview(self._conn, food_id, self._ingredient_id)
        except Refused as exc:
            self.delta.setText(str(exc))
            return
        counts = preview["counts"]
        self.delta.setText(
            f"Linking would add {counts['added']}, change {counts['changed']} and remove "
            f"{counts['removed']} values — {counts['before']} → {counts['after']} known")
        rows = ([("+", r) for r in preview["added"]] + [("~", r) for r in preview["changed"]])
        for index, (mark, row) in enumerate(rows[:PREVIEW_ROWS]):
            value = (f"{row['after']:g}" if row["before"] is None
                     else f"{row['before']:g} → {row['after']:g}")
            self._grid.addWidget(label(mark, colour=GOOD if mark == "+" else MUTED), index, 0)
            self._grid.addWidget(label(row["nutrient_key"]), index, 1)
            self._grid.addWidget(label(value, colour=MUTED), index, 2)
        self._grid.setColumnStretch(3, 1)
