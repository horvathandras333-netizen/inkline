"""The latency HUD: a few lines of figures in a corner of the target."""

from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter

from inkline import config
from inkline.protocol import Stats

FAMILIES = ["JetBrains Mono", "Cascadia Mono", "Consolas"]
CORNER = 4.0
NO_PHONE = "No phone is connected"


def lines(stats: Stats | None) -> list[str]:
    if stats is None:
        return [NO_PHONE]
    if not stats.count:
        return ["Draw to see the latency"]
    return [
        f"asked to paint  p50 {stats.request_p50:5.1f}  p95 {stats.request_p95:5.1f} ms",
        f"painted         p50 {stats.paint_p50:5.1f}  p95 {stats.paint_p95:5.1f} ms",
        f"{stats.count} samples, clocks within {stats.clock_error:.1f} ms",
    ]


class Hud:
    """`scale` is that of the monitor. All else is in real pixels."""

    def __init__(self, settings: config.Hud) -> None:
        self._settings = settings
        self.stats: Stats | None = None
        self.shown = False

    def area(self, scale: float) -> QRect:
        """The pixels it covers now, in the top left corner."""
        if not self.shown:
            return QRect()
        metrics = QFontMetrics(self._font(scale))
        text = lines(self.stats)
        gap = self._gap(metrics)
        width = max(metrics.horizontalAdvance(line) for line in text) + 2 * gap
        height = len(text) * metrics.lineSpacing() + 2 * gap
        margin = round(self._settings.margin * scale)
        return QRect(margin, margin, width, height)

    def draw(self, painter: QPainter, scale: float) -> None:
        area = self.area(scale)
        font = self._font(scale)
        metrics = QFontMetrics(font)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._settings.ground_colour))
        painter.drawRoundedRect(area, CORNER * scale, CORNER * scale)
        painter.setFont(font)
        slow = self.stats is not None and self.stats.request_p95 > self._settings.good_p95_ms
        gap = self._gap(metrics)
        at = area.topLeft() + QPoint(gap, gap + metrics.ascent())
        for number, line in enumerate(lines(self.stats)):
            mark = slow and number == 0
            painter.setPen(
                QColor(self._settings.slow_colour if mark else self._settings.text_colour)
            )
            painter.drawText(at, line)
            at += QPoint(0, metrics.lineSpacing())

    def _font(self, scale: float) -> QFont:
        font = QFont(FAMILIES)
        font.setPixelSize(max(1, round(self._settings.text_size * scale)))
        return font

    @staticmethod
    def _gap(metrics: QFontMetrics) -> int:
        return math.ceil(metrics.lineSpacing() / 2)
