"""The linking tab driven offscreen against a small database: every button calls the
library and the result shows up in the database and on screen."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QDialog, QLabel, QMessageBox  # noqa: E402

from nutrimap_registry_prototype.gui import __main__ as gui_main  # noqa: E402
from nutrimap_registry_prototype.gui import linking_tab  # noqa: E402
from tests.helpers import food, ingredient, link  # noqa: E402

BROCCOLI = dict(protein=3.0, water=89.0, min_iron=0.7, fiber=2.6, energy=34.0,
                min_calcium=47.0, vit_c=89.0)


@pytest.fixture(scope="session")
def qapp(tmp_path_factory):
    os.environ.setdefault("XDG_CONFIG_HOME", str(tmp_path_factory.mktemp("config")))
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, conn):
    broccoli = ingredient(conn, "Broccoli", "raw")
    link(conn, broccoli, food(conn, "bls_4_0", "G230000", "Brokkoli roh", "Broccoli raw",
                              preparation="raw", **BROCCOLI))
    food(conn, "usda_sr_legacy", "11090", "Broccoli, raw", preparation="raw",
         protein=2.8, water=89.3, min_iron=0.73, fiber=2.6, energy=34.0, min_calcium=47.0,
         min_zinc=0.41)
    apple = ingredient(conn, "Apple", "raw")
    link(conn, apple, food(conn, "bls_4_0", "F110100", "Apfel roh", "Apple raw", water=85.6),
         origin="manual", state="confirmed")
    conn.commit()
    win = gui_main.MainWindow(conn)
    yield win
    win.close()


def tab(window):
    return window.linking


def state_of(conn, source_food_id):
    row = conn.execute("SELECT l.state FROM ingredient_foods l JOIN foods f ON f.id = l.food_id "
                       "WHERE f.source_food_id = ?", (source_food_id,)).fetchone()
    return row[0] if row else None


def texts(widget):
    return [w.text() for w in widget.findChildren(QLabel)]


def test_the_worst_guess_comes_first_and_its_ladder_shows(window):
    t = tab(window)
    assert t.base_list.count() == 2
    assert t.base_list.currentItem().text().startswith("Broccoli")
    assert t.ingredient_title.text() == "Broccoli · raw"
    assert t.ladder_layout.count() == 4          # three sources plus the stretch
    assert any("Brokkoli roh" in text for text in texts(t))
    assert t.terms_en.text() == "broccoli"


def test_search_a_source_preview_and_link(window, conn):
    t = tab(window)
    t.select_source("usda_sr_legacy")
    panel = t.candidates
    assert panel.list.count() == 1
    assert "Linking would add 1" in panel.delta.text()
    assert "agrees on" in panel.agreement.text()
    assert state_of(conn, "11090") is None, "the preview changed nothing"
    panel.link_button.click()
    assert state_of(conn, "11090") == "confirmed"
    assert "Linked Broccoli, raw as confirmed" in window.statusBar().currentMessage()


def test_confirm_reject_and_restore_a_guess(window, conn):
    t = tab(window)
    food_id = conn.execute("SELECT id FROM foods WHERE source_food_id = 'G230000'").fetchone()[0]
    t.set_state(food_id, "confirmed")
    assert state_of(conn, "G230000") == "confirmed"
    t.base_list.setCurrentRow(next(i for i in range(t.base_list.count())
                                   if t.base_list.item(i).text().startswith("Broccoli")))
    t.reject_link(food_id)
    assert state_of(conn, "G230000") is None
    assert conn.execute("SELECT count(*) FROM match_decisions").fetchone()[0] == 1
    assert "Rejected" in window.statusBar().currentMessage()
    t.restore_link(food_id)
    assert state_of(conn, "G230000") == "guess"


def test_never_propose_hides_the_candidate(window, conn):
    t = tab(window)
    t.select_source("usda_sr_legacy")
    t.candidates.reject_button.click()
    assert conn.execute("SELECT source_food_id FROM match_decisions").fetchone()[0] == "11090"
    t.select_source("usda_sr_legacy")
    assert t.candidates.list.count() == 0


def test_a_refusal_is_shown_not_raised(window, conn):
    t = tab(window)
    held = conn.execute("SELECT id FROM foods WHERE source_food_id = 'F110100'").fetchone()[0]
    t.restore_link(held)                        # held by Apple: refused
    assert "already backs 'Apple'" in window.statusBar().currentMessage()


def test_new_ingredient_and_saving_names(window, conn, monkeypatch):
    t = tab(window)
    monkeypatch.setattr(linking_tab.NewIngredientDialog, "exec",
                        lambda self: QDialog.DialogCode.Accepted)
    monkeypatch.setattr(linking_tab.NewIngredientDialog, "values", lambda self: ("Kale", "raw"))
    t._new_ingredient("")
    assert t.ingredient_title.text() == "Kale · raw"
    t.terms_en.setText("kale, borecole")
    t.terms_de.setText("Grünkohl")
    t.save_terms()
    terms = conn.execute("SELECT lang, term FROM food_terms WHERE concept = 'kale' "
                         "ORDER BY id").fetchall()
    assert [tuple(r) for r in terms] == [("en", "kale"), ("en", "borecole"), ("de", "grünkohl")]


def test_main_explains_a_missing_database(qapp, tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *args: shown.append(args[2]))
    monkeypatch.setattr(gui_main, "QApplication", lambda argv: qapp)
    assert gui_main.main(["--db", str(tmp_path / "missing.db")]) == 1
    assert "build_db.py" in shown[0]


# --- the sources tab -------------------------------------------------------------------


def test_sources_show_counts_and_the_attribution(window):
    tab_ = window.sources
    assert tab_.source_list.count() == 3
    assert tab_.source_list.item(0).text().startswith("Bundeslebensmittelschlüssel 4.0")
    assert "Licence: CC BY 4.0" in tab_.meta.text() and "Max Rubner" in tab_.meta.text()
    assert tab_.record_count.text() == "2 of 2 records"
    tab_.filter_combo.setCurrentIndex(tab_.filter_combo.findData("unclaimed"))
    assert tab_.record_count.text() == "no records in this filter"


def test_switching_a_source_asks_first_and_moves_the_values(window, conn, monkeypatch):
    tab_ = window.sources
    asked = []

    def answer(reply):
        def question(_parent, _title, text):
            asked.append(text)
            return reply
        return question

    monkeypatch.setattr(QMessageBox, "question", answer(QMessageBox.StandardButton.No))
    tab_.toggle.click()
    assert "would disappear" in asked[0]
    assert conn.execute("SELECT enabled FROM sources WHERE key = 'bls_4_0'").fetchone()[0] == 1
    assert tab_.toggle.isChecked()

    monkeypatch.setattr(QMessageBox, "question", answer(QMessageBox.StandardButton.Yes))
    tab_.toggle.click()
    assert conn.execute("SELECT enabled FROM sources WHERE key = 'bls_4_0'").fetchone()[0] == 0
    assert tab_.source_list.item(0).text().split("\n")[1].startswith("switched off")
    assert "disabled" in window.statusBar().currentMessage()
    assert "0 of 22 nutrients known" in window.linking.coverage.text(), "linking tab reloaded"
