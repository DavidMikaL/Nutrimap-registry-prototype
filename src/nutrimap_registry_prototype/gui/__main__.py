"""Start the desktop tool:  python -m nutrimap_registry_prototype.gui [--db nutrimap.db]"""

import argparse
import sys
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMainWindow, QMessageBox, QTabWidget

from nutrimap_registry_prototype import db
from nutrimap_registry_prototype.gui.common import STYLESHEET
from nutrimap_registry_prototype.gui.linking_tab import LinkingTab
from nutrimap_registry_prototype.gui.sources_tab import SourcesTab

# The project folder when run from a checkout (src/nutrimap_registry_prototype/gui -> project root).
DEFAULT_DB = Path(__file__).resolve().parents[3] / "nutrimap.db"
DISCLAIMER = "Nutrient values are estimates from public tables, not medical advice."


class MainWindow(QMainWindow):
    def __init__(self, conn):
        super().__init__()
        self.setWindowTitle("Nutrimap Registry Prototype")
        self.resize(1500, 900)
        tabs = QTabWidget()
        self.linking = LinkingTab(conn, self.show_status)
        self.sources = SourcesTab(conn, self.show_status, on_switched=self.linking.reload_bases)
        tabs.addTab(self.linking, "Ingredients")
        tabs.addTab(self.sources, "Sources")
        self.setCentralWidget(tabs)
        self.statusBar().showMessage(DISCLAIMER)
        self.linking.reload_bases()
        self.sources.reload()

    def show_status(self, text: str) -> None:
        self.statusBar().showMessage(text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    args = parser.parse_args(argv)

    app = QApplication(sys.argv[:1])
    app.setStyle("Fusion")
    app.setStyleSheet(STYLESHEET)
    try:
        conn = db.open_existing(args.db)
    except db.DatabaseError as exc:
        QMessageBox.critical(None, "No project database",
                             f"{exc}\n\nBuild it first:\n  python scripts/build_db.py")
        return 1
    window = MainWindow(conn)
    window.show()
    result = app.exec()
    conn.close()
    return result


if __name__ == "__main__":
    sys.exit(main())
