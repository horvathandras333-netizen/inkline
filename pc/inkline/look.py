"""How Inkline's own windows look: fonts, style sheet and the parts they share.

The colours are at the top of `tray.py`. The fonts are the phone's own files, which the
build copies into the packaged app.
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from inkline.config import DEFAULTS_PATH
from inkline.tray import (
    BORDER,
    BUTTON,
    BUTTON_TEXT,
    CARD,
    GROUND,
    HIGHLIGHT,
    MUTED_TEXT,
    SECOND_TEXT,
    SIGNAL,
    TEXT,
    app_icon,
)

FONT_FOLDERS = (
    DEFAULTS_PATH.parent / "fonts",
    DEFAULTS_PATH.parent.parent / "android" / "app" / "src" / "main" / "res" / "font",
)
FONT_FILES = ("inter.ttf", "jetbrains_mono.ttf", "archivo.ttf")
MONO = '"JetBrains Mono", "Cascadia Mono", Consolas'
EXPANDED = 125.0
"""Archivo's width axis at its widest."""
MARGIN, GAP, SMALL_GAP = 24, 16, 8
CORNER, TICK_BOX = 4, 16
STYLE = f"""
    QWidget {{ background: {GROUND}; color: {TEXT}; font-family: Inter, "Segoe UI"; font-size: 14px; }}
    QLabel#title {{ font-family: Archivo, "Segoe UI"; font-size: 20px; font-weight: 700; }}
    QLabel#heading {{ font-size: 16px; font-weight: 600; }}
    QLabel#text {{ color: {SECOND_TEXT}; }}
    QLabel#small {{ color: {MUTED_TEXT}; font-size: 12px; }}
    QLabel#signal {{ color: {SIGNAL}; }}
    QLabel#code, QLabel#command {{
        background: {CARD}; border: 1px solid {BORDER}; border-radius: {CORNER}px; padding: 16px;
        font-family: {MONO}; font-size: 40px;
    }}
    QLabel#command {{ padding: 12px; font-size: 12px; }}
    QLineEdit {{
        background: {CARD}; border: 1px solid {BORDER}; border-radius: {CORNER}px; padding: 7px 8px;
        selection-background-color: {BUTTON}; selection-color: {BUTTON_TEXT};
    }}
    QLineEdit#value {{ font-family: {MONO}; font-size: 13px; }}
    QLineEdit:focus, QPushButton:focus {{ border-color: {HIGHLIGHT}; }}
    QPushButton {{
        background: {CARD}; border: 1px solid {BORDER}; border-radius: {CORNER}px; padding: 8px 20px;
    }}
    QPushButton:hover {{ border-color: {MUTED_TEXT}; }}
    QPushButton:disabled {{ color: {MUTED_TEXT}; }}
    QPushButton#main:enabled {{
        background: {BUTTON}; color: {BUTTON_TEXT}; border-color: {BUTTON};
    }}
    QPushButton#main:focus {{ border-color: {HIGHLIGHT}; }}
    QPushButton#link {{
        background: {GROUND}; border-color: {GROUND}; color: {HIGHLIGHT}; padding: 8px 0;
    }}
    QPushButton#link:hover, QPushButton#link:focus {{ text-decoration: underline; }}
"""  # noqa: E501


def load_fonts() -> list[str]:
    """Once for each program. Returns the files that can't be used: Windows' own fonts then do."""
    missing = []
    for name in FONT_FILES:
        path = next((each / name for each in FONT_FOLDERS if (each / name).is_file()), None)
        if path is None or QFontDatabase.addApplicationFont(str(path)) < 0:
            missing.append(name)
    return missing


class Window(QWidget):
    """A window with a title of its own, rows below each other, and buttons at the end."""

    def __init__(self, title: str, width: int) -> None:
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle(title)
        self.setWindowIcon(app_icon())
        self.setStyleSheet(STYLE)
        self.setFixedWidth(width)
        self.rows = QVBoxLayout(self)
        self.rows.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        self.rows.setSpacing(GAP)
        self.title = label("title", title)
        self.rows.addWidget(self.title)

    def add_buttons(self, *right: QPushButton, left: QPushButton | None = None) -> None:
        row = QHBoxLayout()
        row.setSpacing(SMALL_GAP)
        if left is not None:
            row.addWidget(left)
        row.addStretch()
        for each in right:
            row.addWidget(each)
        self.rows.addLayout(row)

    def fit(self) -> None:
        """As high as what it shows. Qt alone cuts off text that takes more than one line."""
        self.rows.activate()
        self.setFixedHeight(self.rows.totalHeightForWidth(self.width()))


def label(name: str, text: str = "") -> QLabel:
    """`name` is one of the styles above."""
    made = QLabel(text)
    made.setObjectName(name)
    made.setTextFormat(Qt.TextFormat.PlainText)  # A phone chooses its own name.
    made.setWordWrap(True)
    if name == "title":
        font = QFont("Archivo")
        font.setVariableAxis(QFont.Tag("wdth"), EXPANDED)
        made.setFont(font)
    return made


def button(text: str, name: str = "") -> QPushButton:
    made = QPushButton(text)
    made.setObjectName(name)
    return made


class Tick(QCheckBox):
    """A box with a tick. A style sheet can only show one from a picture file."""

    def sizeHint(self) -> QSize:
        text = self.fontMetrics().size(0, self.text())
        return QSize(TICK_BOX + SMALL_GAP + text.width(), max(TICK_BOX, text.height()) + SMALL_GAP)

    def hitButton(self, position) -> bool:
        return self.rect().contains(position)

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(0.5, (self.height() - TICK_BOX) / 2 + 0.5, TICK_BOX - 1, TICK_BOX - 1)
        on = self.isChecked() and self.isEnabled()
        edge = HIGHLIGHT if self.hasFocus() else BUTTON if on else MUTED_TEXT
        painter.setPen(QPen(QColor(edge), 1))
        painter.setBrush(QColor(BUTTON if on else CARD))
        painter.drawRoundedRect(box, CORNER, CORNER)
        if self.isChecked():
            painter.setPen(QPen(QColor(BUTTON_TEXT if on else MUTED_TEXT), 2))
            corners = [
                box.topLeft() + QPointF(*each) for each in ((3.5, 7.5), (6.5, 10.5), (11.5, 4.5))
            ]
            painter.drawPolyline(QPolygonF(corners))
        painter.setPen(QColor(TEXT if self.isEnabled() else MUTED_TEXT))
        text = self.rect().adjusted(TICK_BOX + SMALL_GAP, 0, 0, 0)
        painter.drawText(text, Qt.AlignmentFlag.AlignVCenter, self.text())
