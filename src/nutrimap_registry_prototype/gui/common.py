"""Small helpers and the stylesheet shared by the GUI modules.

The GUI uses Qt's light Fusion style and only colours what carries meaning: link states and
verdicts. Every colour below is chosen for a light background.
"""

from PySide6.QtWidgets import QLabel

SOURCE_SHORT = {"bls_4_0": "BLS", "usda_foundation": "USDA Foundation",
                "usda_sr_legacy": "USDA SR Legacy"}
ORIGIN_LABEL = {"llm": "LLM", "manual": "you"}

GOOD, BAD, UNSURE, MUTED = "#2e7d32", "#c62828", "#a66a00", "#6b7280"
STATE_COLOUR = {"guess": UNSURE, "confirmed": GOOD, "rejected": BAD}
VERDICT_COLOUR = {"corroborated": GOOD, "disagrees": BAD, "thin": UNSURE,
                  "nothing to compare": MUTED}
STATUS_COLOUR = {"match": GOOD, "unstated": UNSURE, "mismatch": BAD}

STYLESHEET = f"""
QLabel#title {{ font-size: 16pt; font-weight: 600; }}
QLabel#header {{ font-weight: 600; }}
QLabel#muted {{ color: {MUTED}; }}
QWidget#rung {{ border: 1px solid #d0d5dd; border-radius: 4px; }}
QListWidget::item {{ padding: 3px 2px; border-bottom: 1px solid #e5e7eb; }}
QListWidget::item:selected {{ background: #2f6fbf; color: white; }}
"""


def plural(count: int, word: str) -> str:
    suffix = "" if count == 1 else ("es" if word.endswith(("s", "sh", "ch", "x")) else "s")
    return f"{count} {word}{suffix}"


def status_text(status) -> str:
    return status or "unspecified"


def fit(score: float) -> str:
    """A badness score as the fit a person reads: 0.9 off is a 10 % fit."""
    return f"{round((1 - score) * 100)} %"


def names(name: str | None, name_en: str | None) -> str:
    """Both names of a record when they differ: BLS has German and English."""
    shown = [n for n in (name, name_en) if n]
    if len(set(shown)) < 2:
        return shown[0] if shown else "—"
    return f"{shown[0]}  ({shown[1]})"


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def span(text: str, colour: str) -> str:
    return f'<span style="color:{colour}">{escape(text)}</span>'


def label(text: str = "", name: str | None = None, colour: str | None = None,
          wrap: bool = True) -> QLabel:
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    if colour:
        widget.setStyleSheet(f"color: {colour};")
    widget.setWordWrap(wrap)
    return widget


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())
