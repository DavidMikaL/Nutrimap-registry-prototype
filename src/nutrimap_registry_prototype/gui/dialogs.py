from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit

from nutrimap_registry_prototype.gui.common import status_text
from nutrimap_registry_prototype.links import PREPARATIONS


class NewIngredientDialog(QDialog):
    """A new ingredient, or a new status of an existing one (`name` given)."""

    def __init__(self, parent=None, name: str = ""):
        super().__init__(parent)
        self.setWindowTitle("New status" if name else "New ingredient")
        layout = QFormLayout(self)
        self.name_edit = QLineEdit(name)
        self.status_combo = QComboBox()
        for status in (None, *PREPARATIONS):
            self.status_combo.addItem(status_text(status), status)
        layout.addRow("Name", self.name_edit)
        layout.addRow("Status", self.status_combo)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def values(self) -> tuple[str, str | None]:
        return self.name_edit.text().strip(), self.status_combo.currentData()
