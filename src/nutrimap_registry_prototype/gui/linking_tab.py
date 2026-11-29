"""Review the links between ingredients and source records, worst first.

Left to right, the way the linking works:

  bases        every ingredient name once; the worst-fitting main link first
  status       the base's variants (raw, cooked ...), each linked to its own records
  links        the selected variant, one block per source in priority order
  candidates   the records of one source that could be linked instead

A link imported automatically arrives as a guess and already supplies values; this is where
a person confirms or rejects it. A link made here by hand is confirmed.
"""

import sqlite3

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nutrimap_registry_prototype import lexicon, links
from nutrimap_registry_prototype.errors import Refused
from nutrimap_registry_prototype.gui.candidates import CandidatePanel
from nutrimap_registry_prototype.gui.common import fit, label, plural, status_text
from nutrimap_registry_prototype.gui.dialogs import NewIngredientDialog
from nutrimap_registry_prototype.gui.ladder import Actions, build_rung

DEBOUNCE_MS = 250
SORTS = [("worst", "Worst main link first"), ("name", "Name")]


class LinkingTab(QWidget):
    def __init__(self, conn: sqlite3.Connection, show_status, parent=None):
        super().__init__(parent)
        self._conn = conn
        self._status = show_status          # writes one line into the window's status bar
        self._bases: list[dict] = []
        self._base: dict | None = None
        self._ingredient_id: int | None = None
        self._ladder: dict | None = None
        self._source_key: str | None = None
        self._actions = Actions(search_source=self.select_source, set_state=self.set_state,
                                reject=self.reject_link, restore=self.restore_link)

        body = QHBoxLayout(self)
        body.setSpacing(14)
        body.addWidget(self._base_column())
        body.addWidget(self._status_column())
        body.addWidget(self._links_column(), 1)
        self.candidates = CandidatePanel(conn, on_link=self.link_candidate,
                                         on_reject=self.reject_candidate)
        self.candidates.setFixedWidth(380)
        body.addWidget(self.candidates)

    # --- layout -----------------------------------------------------------------------

    def _base_column(self) -> QWidget:
        column = QWidget()
        column.setFixedWidth(270)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        self.base_search = QLineEdit()
        self.base_search.setPlaceholderText("Search, German or English…")
        self._base_timer = QTimer(self)
        self._base_timer.setSingleShot(True)
        self._base_timer.setInterval(DEBOUNCE_MS)
        self._base_timer.timeout.connect(self.reload_bases)
        self.base_search.textEdited.connect(lambda _t: self._base_timer.start())
        self.unconfirmed_check = QCheckBox("Unconfirmed only")
        self.unconfirmed_check.setToolTip("Hide bases whose every status is confirmed")
        self.unconfirmed_check.toggled.connect(lambda _c: self.reload_bases())
        self.sort_combo = QComboBox()
        for key, text in SORTS:
            self.sort_combo.addItem(text, key)
        self.sort_combo.currentIndexChanged.connect(lambda _i: self.reload_bases())
        self.base_count = label(name="muted")
        self.base_list = QListWidget()
        self.base_list.setWordWrap(True)
        self.base_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.base_list.currentItemChanged.connect(self._on_base_selected)
        new_button = QPushButton("New ingredient…")
        new_button.clicked.connect(lambda: self._new_ingredient(""))
        for widget in (label("Bases", name="header"), self.base_search, self.unconfirmed_check,
                       self.sort_combo, self.base_count):
            layout.addWidget(widget)
        layout.addWidget(self.base_list, 1)
        layout.addWidget(new_button)
        return column

    def _status_column(self) -> QWidget:
        column = QWidget()
        column.setFixedWidth(170)
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        self.status_list = QListWidget()
        self.status_list.setWordWrap(True)
        self.status_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.status_list.currentItemChanged.connect(self._on_status_selected)
        self.add_status_button = QPushButton("+ Status…")
        self.add_status_button.setEnabled(False)
        self.add_status_button.clicked.connect(
            lambda: self._new_ingredient(self._base["name"] if self._base else ""))
        layout.addWidget(label("Status", name="header"))
        layout.addWidget(label("Each status is linked to its own records.", name="muted"))
        layout.addWidget(self.status_list, 1)
        layout.addWidget(self.add_status_button)
        return column

    def _links_column(self) -> QWidget:
        column = QWidget()
        layout = QVBoxLayout(column)
        layout.setContentsMargins(0, 0, 0, 0)
        self.ingredient_title = label("Select a base", name="title")
        self.coverage = label(name="muted")
        layout.addWidget(self.ingredient_title)
        layout.addWidget(self.coverage)

        terms = QHBoxLayout()
        self.terms_en = QLineEdit()
        self.terms_en.setPlaceholderText("English names, comma separated")
        self.terms_de = QLineEdit()
        self.terms_de.setPlaceholderText("German names, comma separated")
        self.terms_button = QPushButton("Save names")
        self.terms_button.setToolTip("The names this food is found by, in both languages")
        self.terms_button.setEnabled(False)
        self.terms_button.clicked.connect(self.save_terms)
        for edit in (self.terms_en, self.terms_de):
            edit.textEdited.connect(lambda _t: self.terms_button.setEnabled(True))
        terms.addWidget(label("Also known as", name="muted", wrap=False))
        terms.addWidget(self.terms_en, 1)
        terms.addWidget(self.terms_de, 1)
        terms.addWidget(self.terms_button)
        layout.addLayout(terms)

        area = QScrollArea()
        area.setWidgetResizable(True)
        host = QWidget()
        self.ladder_layout = QVBoxLayout(host)
        self.ladder_layout.setContentsMargins(0, 0, 0, 0)
        self.ladder_layout.addStretch(1)
        area.setWidget(host)
        layout.addWidget(area, 1)
        return column

    # --- writing ----------------------------------------------------------------------

    def _write(self, action, *args, **kwargs):
        """Run one library write in its own transaction. A refusal is shown, not raised."""
        try:
            with self._conn:
                return action(self._conn, *args, **kwargs)
        except Refused as exc:
            self._status(str(exc))
            return None

    # --- loading ----------------------------------------------------------------------

    def reload_bases(self, select_key=None, select_ingredient=None) -> None:
        """Reload the base list, keeping the selection where it still exists."""
        if select_key is None and self._base is not None:
            select_key = self._base["key"]
        if select_ingredient is None:
            select_ingredient = self._ingredient_id
        self._bases = links.bases(self._conn, unconfirmed_only=self.unconfirmed_check.isChecked(),
                                  sort=self.sort_combo.currentData(),
                                  q=self.base_search.text().strip() or None)
        self.base_list.blockSignals(True)
        self.base_list.clear()
        chosen = None
        for base in self._bases:
            item = QListWidgetItem(f"{base['name']}\n{self._base_summary(base)}")
            item.setData(Qt.ItemDataRole.UserRole, base["key"])
            self.base_list.addItem(item)
            if base["key"] == select_key:
                chosen = item
        if chosen is None and self.base_list.count():
            chosen = self.base_list.item(0)
        self.base_list.setCurrentItem(chosen)
        self.base_list.blockSignals(False)
        self.base_count.setText(plural(len(self._bases), "base"))
        if chosen is None:
            self._base = None
            self._render_statuses(None)
        else:
            self._base = next(b for b in self._bases
                              if b["key"] == chosen.data(Qt.ItemDataRole.UserRole))
            self._render_statuses(select_ingredient)

    @staticmethod
    def _base_summary(base: dict) -> str:
        parts = []
        if base["score"] is not None:
            parts.append(f"main link fits {fit(base['score'])}")
        if base["guesses"]:
            parts.append(plural(base["guesses"], "guess"))
        unlinked = sum(1 for v in base["variants"] if v["state"] == "unlinked")
        if unlinked:
            parts.append(f"{unlinked} not linked")
        return " · ".join(parts) or "confirmed"

    @staticmethod
    def _variant_summary(variant: dict) -> str:
        if variant["state"] == "unlinked":
            return "not linked"
        if variant["state"] == "confirmed":
            return "confirmed"
        text = plural(variant["guesses"], "guess")
        if variant["score"] is not None:
            text += f", main link fits {fit(variant['score'])}"
        return text

    def _render_statuses(self, select_ingredient) -> None:
        self.status_list.blockSignals(True)
        self.status_list.clear()
        variants = self._base["variants"] if self._base else []
        chosen = None
        for variant in variants:
            item = QListWidgetItem(
                f"{status_text(variant['status'])}\n{self._variant_summary(variant)}")
            item.setData(Qt.ItemDataRole.UserRole, variant["ingredient_id"])
            self.status_list.addItem(item)
            if variant["ingredient_id"] == select_ingredient:
                chosen = item
        if chosen is None and variants:
            # the status that most needs looking at: the worst main link, else an unlinked one
            first = min(range(len(variants)), key=lambda i: (
                variants[i]["score"] is None, -(variants[i]["score"] or 0),
                variants[i]["state"] != "unlinked"))
            chosen = self.status_list.item(first)
        self.status_list.setCurrentItem(chosen)
        self.status_list.blockSignals(False)
        self.add_status_button.setEnabled(self._base is not None)
        if chosen is not None:
            self.show_ingredient(chosen.data(Qt.ItemDataRole.UserRole))
        else:
            self._clear_links()

    def show_ingredient(self, ingredient_id: int) -> None:
        self._ladder = links.ingredient_ladder(self._conn, ingredient_id)
        self._ingredient_id = ingredient_id
        self._source_key = None
        self._render_ladder()
        self.candidates.reset()

    def _clear_links(self) -> None:
        self._ingredient_id = self._ladder = None
        self.ingredient_title.setText("Select a base")
        self.coverage.setText("")
        self.terms_en.clear()
        self.terms_de.clear()
        self.terms_button.setEnabled(False)
        self._clear_rungs()
        self.candidates.reset()

    def _clear_rungs(self) -> None:
        while self.ladder_layout.count() > 1:
            widget = self.ladder_layout.takeAt(0).widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _render_ladder(self) -> None:
        ladder = self._ladder
        ingredient = ladder["ingredient"]
        self.ingredient_title.setText(
            f"{ingredient['name']} · {status_text(ingredient['preparation'])}")
        records = [r for rung in ladder["rungs"] for r in rung["records"]]
        guesses = sum(1 for r in records if r["state"] == "guess")
        self.coverage.setText(
            f"{ladder['known_nutrients']} of {ladder['tracked_total']} nutrients known · "
            f"{plural(len(records), 'link')}, {guesses} still a guess")
        self.terms_en.setText(", ".join(ladder["terms"]["en"]))
        self.terms_de.setText(", ".join(ladder["terms"]["de"]))
        self.terms_button.setEnabled(False)
        self._clear_rungs()
        for index, rung in enumerate(ladder["rungs"]):
            self.ladder_layout.insertWidget(
                index, build_rung(rung, ingredient["preparation"], self._actions))

    # --- reviewing --------------------------------------------------------------------

    def set_state(self, food_id: int, state: str) -> None:
        if self._write(links.set_link_state, food_id, state) is not None:
            self._status("Confirmed." if state == "confirmed" else "Put back to guess.")
            self._after_review(advance=state == "confirmed")

    def reject_link(self, food_id: int) -> None:
        delta = self._write(links.unlink_food, food_id)
        if delta is not None:
            counts = delta["counts"]
            self._status(f"Rejected: {counts['removed']} values lost, {counts['changed']} now "
                         f"come from another record. It will not be proposed here again.")
            self._after_review(advance=True)

    def restore_link(self, food_id: int) -> None:
        if self._write(links.unreject_match, food_id, self._ingredient_id, relink=True) is not None:
            self._status("Restored as a guess.")
            self._after_review(advance=False)

    def link_candidate(self, candidate) -> None:
        delta = self._write(links.link_food, candidate.food_id, self._ingredient_id)
        if delta is not None:
            counts = delta["counts"]
            self._status(f"Linked {candidate.name} as confirmed: {counts['added']} values "
                         f"added, {counts['changed']} changed.")
            self._after_review(advance=False)

    def reject_candidate(self, candidate) -> None:
        if self._write(links.reject_match, candidate.food_id, self._ingredient_id) is not None:
            self._status(f"{candidate.name} will not be proposed for this ingredient again.")
            self._after_review(advance=False)

    def _after_review(self, advance: bool) -> None:
        """Reload; when the variant just reviewed has no guess left, move on to the next
        one that needs looking at: another status of this base, else the next base."""
        key = self._base["key"] if self._base else None
        ingredient_id, source_key = self._ingredient_id, self._source_key
        self.reload_bases(select_key=key, select_ingredient=ingredient_id)
        if advance and self._base is not None and self._base["key"] == key:
            current = next((v for v in self._base["variants"]
                            if v["ingredient_id"] == ingredient_id), None)
            if current is None or not current["guesses"]:
                waiting = [v for v in self._base["variants"] if v["guesses"]]
                if waiting:
                    self._render_statuses(waiting[0]["ingredient_id"])
                    return
                following = next((b for b in self._bases if b["key"] != key and b["guesses"]),
                                 None)
                if following is not None:
                    self._select_base(following["key"])
                    return
        if source_key and self._ingredient_id == ingredient_id:
            self.select_source(source_key)

    def _select_base(self, key: str) -> None:
        for row in range(self.base_list.count()):
            if self.base_list.item(row).data(Qt.ItemDataRole.UserRole) == key:
                self.base_list.setCurrentRow(row)
                return

    def select_source(self, source_key: str) -> None:
        if self._ladder is None:
            return
        self._source_key = source_key
        rung = next(r for r in self._ladder["rungs"] if r["source_key"] == source_key)
        self.candidates.show_source(self._ingredient_id, source_key, rung["source_name"])

    # --- creating and naming ----------------------------------------------------------

    def _new_ingredient(self, name: str) -> None:
        dialog = NewIngredientDialog(self, name=name)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, status = dialog.values()
        ingredient_id = self._write(links.create_ingredient, name, status)
        if ingredient_id is None:
            return
        self._status(f"Created {name} · {status_text(status)}. Pick a source to search it.")
        if self.unconfirmed_check.isChecked():
            self.unconfirmed_check.setChecked(False)
        self.base_search.clear()
        self.reload_bases(select_key=" ".join(name.split()).lower(),
                          select_ingredient=ingredient_id)

    def save_terms(self) -> None:
        if self._ladder is None:
            return

        def split(text):
            return [part.strip() for part in text.split(",") if part.strip()]

        terms = {"en": split(self.terms_en.text()), "de": split(self.terms_de.text())}
        saved = self._write(lexicon.set_terms, self._ladder["concept"], terms)
        if saved is None:
            return
        self._ladder["terms"] = saved
        self.terms_en.setText(", ".join(saved["en"]))
        self.terms_de.setText(", ".join(saved["de"]))
        self.terms_button.setEnabled(False)
        self._status("Names saved; searches use them from now on.")

    # --- list events ------------------------------------------------------------------

    def _on_base_selected(self, current, _previous) -> None:
        if current is None:
            self._base = None
            self._render_statuses(None)
            return
        key = current.data(Qt.ItemDataRole.UserRole)
        self._base = next(b for b in self._bases if b["key"] == key)
        self._render_statuses(None)

    def _on_status_selected(self, current, _previous) -> None:
        if current is not None:
            self.show_ingredient(current.data(Qt.ItemDataRole.UserRole))
