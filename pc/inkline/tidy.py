"""Python's memory clean-up, moved to moments when the pen rests.

A full clean-up looks at every sample and curve point there is. That took up to
20 ms in the middle of a long stroke, which is most of the time a sample may
take to reach the screen.
"""

from __future__ import annotations

import gc

from PySide6.QtCore import QObject, QTimer


class Tidy(QObject):
    """Turns the automatic clean-up off for the whole process. One is enough."""

    def __init__(self, after_s: float, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(round(after_s * 1000))
        self._timer.timeout.connect(self.tidy)
        self._from_scratch = True
        gc.disable()
        self.tidy()

    def ink_arrived(self) -> None:
        self._timer.start()

    def phone_left(self) -> None:
        """Its connection isn't needed any more, and was perhaps frozen while it was."""
        self._from_scratch = True
        self._timer.start()

    def tidy(self) -> None:
        if self._from_scratch:
            self._from_scratch = False
            gc.unfreeze()
        gc.collect()
        # What is in use now needs no second look, so the next time is as quick.
        gc.freeze()
