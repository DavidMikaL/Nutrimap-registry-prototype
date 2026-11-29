"""The sources of the project: licence and citation, their records, and an on/off switch.

Switching a source off takes its values out of every ingredient; links and their review
states are kept, so switching it back restores everything. Before the switch the user sees
what it would do, measured by the library (catalog.source_impact).
"""

import sqlite3

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from nutrimap_registry_prototype import catalog
from nutrimap_registry_prototype.errors import Refused
from nutrimap_registry_prototype.gui.common import label, names

DEBOUNCE_MS = 250
PAGE = 100
FILTERS = [("all", "All records"), ("unclaimed", "Not linked"), ("linked", "Linked"),
           ("rejected", "Rejected somewhere")]


class SourcesTab(QWidget):
    def __init__(self, conn: sqlite3.Connection, show_status, on_switched, parent=None):
        super().__init__(parent)
        self._conn = conn
        self._status = show_status
        self._on_switched = on_switched     # the linking tab reloads, since values moved
        self._sources: list[dict] = []
        self._source: dict | None = None

        body = QHBoxLayout(self)
        body.setSpacing(16)
        left = QVBoxLayout()
        left.addWidget(label("Sources", name="header"))
        left.addWidget(label("Switching a source off takes its values out everywhere. "
                             "Links and review states are kept.", name="muted"))
        self.source_list = QListWidget()
        self.source_list.setWordWrap(True)
        self.source_list.setFixedWidth(300)
        self.source_list.currentItemChanged.connect(self._on_source_selected)
        left.addWidget(self.source_list, 1)
        body.addLayout(left)

        right = QVBoxLayout()
        head = QHBoxLayout()
        self.title = label("Select a source", name="title")
        self.toggle = QCheckBox("Enabled")
        self.toggle.setEnabled(False)
        # clicked, not toggled: the box only changes once the question was answered
        self.toggle.clicked.connect(self._on_toggle)
        head.addWidget(self.title, 1)
        head.addWidget(self.toggle)
        right.addLayout(head)
        self.meta = label(name="muted")
        self.meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        right.addWidget(self.meta)

        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search records by name or id…")
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(DEBOUNCE_MS)
        self._timer.timeout.connect(self.reload_records)
        self.search.textEdited.connect(lambda _t: self._timer.start())
        self.filter_combo = QComboBox()
        for key, text in FILTERS:
            self.filter_combo.addItem(text, key)
        self.filter_combo.currentIndexChanged.connect(lambda _i: self.reload_records())
        filters.addWidget(self.search, 1)
        filters.addWidget(self.filter_combo)
        right.addLayout(filters)
        self.record_list = QListWidget()
        self.record_list.setWordWrap(True)
        self.record_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        right.addWidget(self.record_list, 1)
        self.record_count = label(name="muted")
        right.addWidget(self.record_count)
        body.addLayout(right, 1)

    def reload(self, select_key: str | None = None) -> None:
        self._sources = catalog.list_sources(self._conn)
        if select_key is None and self._source is not None:
            select_key = self._source["key"]
        self.source_list.blockSignals(True)
        self.source_list.clear()
        chosen = 0
        for index, source in enumerate(self._sources):
            second = (f"priority {source['priority']} · {source['records']} records · "
                      f"{source['linked']} linked")
            if not source["enabled"]:
                second = "switched off · " + second
            item = QListWidgetItem(f"{source['name']}\n{second}")
            item.setData(Qt.ItemDataRole.UserRole, source["key"])
            self.source_list.addItem(item)
            if source["key"] == select_key:
                chosen = index
        self.source_list.blockSignals(False)
        if self._sources:
            self.source_list.setCurrentRow(chosen)
            self.show_source(self._sources[chosen]["key"])

    def _on_source_selected(self, current, _previous) -> None:
        if current is not None:
            self.show_source(current.data(Qt.ItemDataRole.UserRole))

    def show_source(self, key: str) -> None:
        self._source = next(s for s in self._sources if s["key"] == key)
        source = self._source
        self.title.setText(source["name"])
        # Licence and citation are shown, not hidden in a tooltip: CC BY requires attribution.
        self.meta.setText(f"Licence: {source['licence']}\n{source['citation']}\n{source['url']}")
        self.toggle.setEnabled(True)
        self.toggle.setChecked(source["enabled"])
        self.reload_records()

    def _on_toggle(self) -> None:
        source = self._source
        if source is None:
            return
        self.toggle.setChecked(source["enabled"])      # back until the answer is in
        impact = catalog.source_impact(self._conn, source["key"])
        counts = impact["counts"]
        verb = "Enable" if impact["switching_to"] else "Disable"
        answer = QMessageBox.question(
            self, f"{verb} {source['name']}",
            f"{verb} {source['name']}?\n\n"
            f"{counts['added']} values would appear, {counts['removed']} would disappear and "
            f"{counts['changed']} would change: {counts['before']} → {counts['after']} in "
            f"total.\n\nReversible: links and their review states are kept.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            with self._conn:
                catalog.set_source_enabled(self._conn, source["key"], impact["switching_to"])
        except Refused as exc:
            self._status(str(exc))
            return
        self._status(f"{source['name']} {'enabled' if impact['switching_to'] else 'disabled'}: "
                     f"{counts['after']} values resolved.")
        self.reload(select_key=source["key"])
        self._on_switched()

    def reload_records(self) -> None:
        if self._source is None:
            return
        page = catalog.source_records(self._conn, self._source["key"],
                                      which=self.filter_combo.currentData(),
                                      q=self.search.text().strip() or None, limit=PAGE)
        self.record_list.clear()
        for row in page["items"]:
            held = (f"linked to {row['ingredient_name']} ({row['state']})"
                    if row["ingredient_name"] else "not linked")
            self.record_list.addItem(QListWidgetItem(
                f"{names(row['name'], row['name_en'])}\n"
                f"{row['source_food_id']} · {held} · {row['known_nutrients']} values"))
        shown = len(page["items"])
        self.record_count.setText(f"{shown} of {page['total']} records" if shown
                                  else "no records in this filter")
