"""The settings that can be changed in a window. All the others are in config.toml.

It writes the user's `config.toml` and tells the app, which then starts again with it.
"""

from __future__ import annotations

import contextlib
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from inkline import config, hotkeys, look, startup, usb
from inkline.hotkeys import PURPOSES
from inkline.identity import pc_name

TITLE = "Settings"
WIDTH = 880
NUMBER_WIDTH = 80
PERCENT = 100.0


@dataclass(frozen=True, slots=True)
class Field:
    section: str
    name: str
    label: str
    unit: str = ""
    factor: float = 1.0
    """From the value in the config to the one that is shown."""


SWITCHES = (
    Field("connection", "lan", "Phones can connect over the network"),
    Field("connection", "discovery", "Phones on the network find this PC by themselves"),
    Field("usb", "enabled", "Phones can connect over a USB cable"),
)
CONNECTION = (
    Field("connection", "name", "Name of this PC"),
    Field("connection", "port", "Port"),
)
DRAWING = (
    Field("ink", "max_width_small", "Thin line", "% of the height", PERCENT),
    Field("ink", "max_width_medium", "Medium line", "% of the height", PERCENT),
    Field("ink", "max_width_large", "Thick line", "% of the height", PERCENT),
    Field("ink", "pressure_curve", "Pressure curve", "lower is wider sooner"),
    Field("ghost", "seconds", "Ghost ink fades in", "seconds"),
)
FILES = (
    Field("png", "folder", "Pictures go to"),
    Field("usb", "adb", "adb.exe"),
)
HOTKEYS = tuple(
    Field("hotkeys", name, text[0].upper() + text[1:]) for name, text in PURPOSES.items()
)
NUMBERS = (
    "port",
    "max_width_small",
    "max_width_medium",
    "max_width_large",
    "pressure_curve",
    "seconds",
)


class SettingsWindow(look.Window):
    saved = Signal()
    """The config has changed."""

    def __init__(self, exe: Path | None) -> None:
        super().__init__(TITLE, WIDTH)
        self._exe = exe
        self._edits: dict[Field, QLineEdit] = {}
        self._ticks: dict[Field, look.Tick] = {}
        self._before: dict[Field, object] = {}

        columns = QHBoxLayout()
        columns.setSpacing(look.MARGIN)
        left, right = QVBoxLayout(), QVBoxLayout()
        for column in (left, right):
            column.setSpacing(look.SMALL_GAP)
            columns.addLayout(column, 1)
        self.rows.addLayout(columns)
        self.rows.addWidget(look.label("heading", "Files"))
        self.rows.addLayout(self._grid(FILES))

        self.startup = look.Tick("Start with Windows")
        self.startup.setEnabled(exe is not None)
        left.addWidget(look.label("heading", "Inkline"))
        left.addWidget(self.startup)
        if exe is None:
            left.addWidget(look.label("small", "Only the packaged Inkline.exe can do that."))
        left.addSpacing(look.SMALL_GAP)
        left.addWidget(look.label("heading", "Connection"))
        for field in SWITCHES:
            tick = self._ticks[field] = look.Tick(field.label)
            left.addWidget(tick)
        left.addLayout(self._grid(CONNECTION))
        left.addStretch()
        right.addWidget(look.label("heading", "Drawing"))
        right.addLayout(self._grid(DRAWING))
        right.addStretch()
        hotkeys = QHBoxLayout()
        hotkeys.setSpacing(look.MARGIN)
        half = (len(HOTKEYS) + 1) // 2
        for some in (HOTKEYS[:half], HOTKEYS[half:]):
            grid = self._grid(some)
            grid.setRowStretch(len(some), 1)
            hotkeys.addLayout(grid, 1)
        self.rows.addWidget(look.label("heading", "Hotkeys"))
        self.rows.addWidget(
            look.label(
                "small",
                "Ctrl, Alt, Shift or Win, one or more of them, then a letter, a digit or F1 to "
                "F24, joined with +. Shift alone isn't enough for a letter or a digit. Leave one "
                "empty to do without it.",
            )
        )
        self.rows.addLayout(hotkeys)
        self.problem = look.label("signal")
        self.rows.addWidget(self.problem)

        folder = look.button("All settings are in config.toml", "link")
        folder.clicked.connect(self._open_folder)
        cancel = look.button("Cancel")
        cancel.clicked.connect(self.close)
        self._save = look.button("Save", "main")
        self._save.clicked.connect(self.save)
        self.add_buttons(cancel, self._save, left=folder)

    def start(self) -> None:
        """Shows what is in the config now."""
        settings, _ = config.load()
        self.problem.setText("")
        self.problem.hide()
        for field, tick in self._ticks.items():
            self._before[field] = getattr(getattr(settings, field.section), field.name)
            tick.setChecked(self._before[field])
        for field, edit in self._edits.items():
            value = self._before[field] = getattr(getattr(settings, field.section), field.name)
            number = isinstance(value, float)
            edit.setText(f"{value * field.factor:.6g}" if number else str(value))
            edit.setCursorPosition(0)
        self._edits[CONNECTION[0]].setPlaceholderText(pc_name())
        self._edits[FILES[1]].setPlaceholderText(usb.find_adb() or "not found")
        self.startup.setChecked(self._exe is not None and startup.is_on(self._exe))
        self.fit()

    def save(self) -> None:
        """Everything, or nothing if one value is wrong."""
        changes: dict[str, dict[str, object]] = {}
        try:
            for field, tick in self._ticks.items():
                self._note(field, tick.isChecked(), changes)
            for field, edit in self._edits.items():
                self._note(field, self._read(field, edit.text().strip()), changes)
            self._check_hotkeys()
        except config.ConfigError as error:
            self._say(str(error))
            return
        on = self.startup.isChecked()
        switched = self._exe is not None and on != startup.is_on(self._exe)
        try:
            if switched:
                startup.switch(on, self._exe)
        except OSError as error:
            self._say(
                f"Windows refuses to change “Start with Windows”: {error.strerror}. Nothing is "
                "saved. Put that tick back as it was to save the rest."
            )
            return
        try:
            if changes:
                config.save(changes)
        except OSError as error:
            if switched:
                with contextlib.suppress(OSError):
                    startup.switch(not on, self._exe)
            self._say(f"The settings can't be saved: {error.strerror}.")
            return
        self.close()
        if changes:
            self.saved.emit()

    def edit(self, section: str, name: str) -> QLineEdit:
        return next(e for f, e in self._edits.items() if (f.section, f.name) == (section, name))

    def tick(self, section: str, name: str) -> look.Tick:
        return next(t for f, t in self._ticks.items() if (f.section, f.name) == (section, name))

    # ---

    def _grid(self, fields: Sequence[Field]) -> QGridLayout:
        grid = QGridLayout()
        grid.setHorizontalSpacing(look.GAP)
        grid.setVerticalSpacing(look.SMALL_GAP)
        for row, field in enumerate(fields):
            edit = self._edits[field] = QLineEdit()
            edit.setObjectName("value")
            edit.returnPressed.connect(self.save)
            name = QLabel(field.label)
            name.setBuddy(edit)
            grid.addWidget(name, row, 0)
            if field.name in NUMBERS:
                edit.setFixedWidth(NUMBER_WIDTH)
                grid.addWidget(edit, row, 1)
                unit = look.label("small", field.unit)
                unit.setWordWrap(False)
                grid.addWidget(unit, row, 2)
                grid.setColumnStretch(2, 1)
            elif field in FILES:
                grid.addWidget(edit, row, 1, 1, 2)
                grid.addWidget(self._browse(field, edit), row, 3)
                grid.setColumnStretch(1, 1)
            else:
                grid.addWidget(edit, row, 1, 1, 2)
        return grid

    def _browse(self, field: Field, edit: QLineEdit) -> QPushButton:
        def choose() -> None:
            now = os.path.expandvars(edit.text()) or edit.placeholderText()
            if field.name == "adb":
                chosen, _ = QFileDialog.getOpenFileName(self, "adb.exe", now, "adb.exe (adb.exe)")
            else:
                chosen = QFileDialog.getExistingDirectory(self, field.label, now)
            if chosen:
                edit.setText(str(Path(chosen)))

        browse = look.button("Browse")
        browse.clicked.connect(choose)
        return browse

    def _read(self, field: Field, text: str) -> object:
        kind = type(self._before[field])
        if kind is str:
            return text
        try:
            number = float(text.replace(",", "."))
        except ValueError:
            raise config.ConfigError(f"“{field.label}” must be a number, not “{text}”.") from None
        if kind is int:
            return int(number) if number.is_integer() else number
        shown_before = float(f"{self._before[field] * field.factor:.6g}")
        # What wasn't touched stays exactly as it is in the config.
        return self._before[field] if number == shown_before else number / field.factor

    def _note(self, field: Field, value: object, changes: dict) -> None:
        if value == self._before[field]:
            return
        problem = config.problem(field.section, field.name, value, field.factor)
        if field.name == "adb" and value and not Path(str(value)).is_file():
            problem = "must be the path of a file that is there"
        if problem:
            raise config.ConfigError(f"“{field.label}” {problem}.")
        changes.setdefault(field.section, {})[field.name] = value

    def _check_hotkeys(self) -> None:
        seen: dict[tuple[int, int], str] = {}
        for field in HOTKEYS:
            text = self._edits[field].text().strip()
            if not text:
                continue
            wanted = hotkeys.parse(text)  # Whatever the order of Ctrl, Alt and Shift.
            if wanted in seen:
                raise config.ConfigError(
                    f"“{seen[wanted]}” and “{field.label}” have the same hotkey."
                )
            seen[wanted] = field.label

    def _say(self, text: str) -> None:
        self.problem.setText(text)
        self.problem.show()
        self.fit()

    def _open_folder(self) -> None:
        folder = config.data_dir()
        folder.mkdir(parents=True, exist_ok=True)
        open_folder(folder)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)


def open_folder(folder: Path) -> None:
    """The tests put something else here, so that no window of Windows opens."""
    os.startfile(folder)
