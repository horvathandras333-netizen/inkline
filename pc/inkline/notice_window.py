"""A window that says what doesn't work and what to do. The texts are in `problems.py`."""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QVBoxLayout, QWidget

from inkline import look
from inkline.problems import ATTENTION, Notice

WIDTH = 560


class NoticeWindow(look.Window):
    settings_wanted = Signal()
    again_wanted = Signal()

    def __init__(self) -> None:
        super().__init__(ATTENTION, WIDTH)
        self._notices: list[Notice] = []
        self._list = QWidget()
        self.rows.addWidget(self._list)
        self._copy = look.button("Copy the commands", "link")
        self._copy.clicked.connect(self._copy_commands)
        self._settings = look.button("Settings")
        self._settings.clicked.connect(self.settings_wanted)
        self._again = look.button("Try again")
        self._again.clicked.connect(self.again_wanted)
        done = look.button("Close", "main")
        done.clicked.connect(self.close)
        self.add_buttons(self._settings, self._again, done, left=self._copy)

    @property
    def notices(self) -> Sequence[Notice]:
        return self._notices

    def tell(
        self, notices: Sequence[Notice], title: str = ATTENTION, *, choices: bool = True
    ) -> None:
        """Shows these instead of what was there. Without `choices` it can only be closed."""
        self._notices = list(notices)
        alone = len(self._notices) == 1
        self.setWindowTitle(title)
        self.title.setText(self._notices[0].title if alone else title)
        new = QWidget()
        rows = QVBoxLayout(new)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(look.SMALL_GAP)
        for number, notice in enumerate(self._notices):
            if number:
                rows.addSpacing(look.SMALL_GAP)
            if not alone:
                rows.addWidget(look.label("heading", notice.title))
            rows.addWidget(look.label("text", notice.text))
            for command in notice.commands:
                shown = look.label("command", command)
                shown.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                rows.addWidget(shown)
        self.rows.replaceWidget(self._list, new)
        self._list.hide()
        self._list.deleteLater()
        self._list = new
        self._copy.setVisible(bool(self._commands()))
        for each in (self._settings, self._again):
            each.setVisible(choices)
        self.fit()

    def _commands(self) -> list[str]:
        return [command for notice in self._notices for command in notice.commands]

    def _copy_commands(self) -> None:
        copy("\n".join(self._commands()))


def copy(text: str) -> None:
    """The tests put something else here, so that they leave the real clipboard alone."""
    QGuiApplication.clipboard().setText(text)
