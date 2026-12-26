"""The window for pairing a phone (PROTOCOL.md 11). It shows what the server says."""

from __future__ import annotations

import time
from collections.abc import Sequence

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent

from inkline import look
from inkline.problems import NOT_CONNECTING
from inkline.server import PairingView

TITLE = "Pair a phone"
WIDTH = 420


class PairingWindow(look.Window):
    opened = Signal()
    """Pairing is to be open, for another few minutes."""
    decided = Signal(bool)
    closed = Signal()
    help_wanted = Signal()

    def __init__(self, pc_name: str) -> None:
        super().__init__(TITLE, WIDTH)
        self._pc_name = pc_name
        self._view = PairingView(0.0)
        self._until = 0.0
        self._paired = ""
        self._addresses: Sequence[str] = ()

        self._text = look.label("text")
        self._code = look.label("code")
        self._code.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._small = look.label("small")
        self._deny = look.button("Deny")
        self._deny.clicked.connect(lambda: self.decided.emit(False))
        self._allow = look.button("Allow", "main")
        self._allow.clicked.connect(lambda: self.decided.emit(True))
        self._again = look.button("Open pairing again", "main")
        self._again.clicked.connect(self.start)
        self._done = look.button("Close")
        self._done.clicked.connect(self.close)
        self._help = look.button(NOT_CONNECTING, "link")
        self._help.clicked.connect(self.help_wanted)
        for row in (self._text, self._code, self._small):
            self.rows.addWidget(row)
        self.add_buttons(self._deny, self._done, self._again, self._allow, left=self._help)

        self._clock = QTimer(self)
        self._clock.setInterval(500)
        self._clock.timeout.connect(self._refresh)

    def start(self) -> None:
        self._paired = ""
        self.opened.emit()
        self._clock.start()

    def show_view(self, view: PairingView) -> None:
        if view.phone:
            self._paired = ""
        self._view = view
        self._until = time.monotonic() + view.seconds_left
        self._refresh()

    def show_paired(self, name: str) -> None:
        self._paired = name
        self._refresh()

    def show_addresses(self, addresses: Sequence[str]) -> None:
        self._addresses = addresses
        self._refresh()

    @property
    def code(self) -> str:
        """The code it shows, without the space. Empty if it shows none."""
        return self._view.code

    # ---

    def _refresh(self) -> None:
        view, left = self._view, max(self._until - time.monotonic(), 0.0)
        small = ""
        if self._paired:
            title, text = f"{self._paired} is paired", "It connects by itself from now on."
        elif view.phone:
            title = f"Type this code on {view.phone}"
            text = (
                "The phone that asks says that the code matches. Look at your own phone."
                if view.matched
                else "Then wait until your phone says that the code matches."
            )
            small = "Only choose Allow if your phone says the code matches."
        elif view.problem:
            title = "The phone can't be saved"
            text = (
                f"Windows says: {view.problem.rstrip('.')}. Make room on this PC, or close the "
                "program that uses Inkline's files. Then open pairing again."
            )
        elif view.out_of_codes:
            title = "Pairing has closed"
            text = "Too many codes were shown. Open pairing again to carry on."
        elif left > 0:
            title = "Waiting for your phone"
            text = f"Open Inkline on your phone, tap its status and choose {self._pc_name}."
            small = f"Pairing is open for {int(left) // 60}:{int(left) % 60:02d}."
            if self._addresses:
                small += f" This PC's address is {' or '.join(self._addresses)}."
        else:
            title, text = "Pairing has closed", "No phone can be paired now."
        self.title.setText(title)
        self._text.setText(text)
        self._code.setText(f"{view.code[:3]} {view.code[3:]}")
        self._small.setText(small)

        choosing = bool(view.phone) and not self._paired
        waiting = left > 0 and not view.out_of_codes
        self._code.setVisible(choosing)
        self._small.setVisible(bool(small))
        self._allow.setVisible(choosing)
        self._allow.setEnabled(view.matched)
        self._deny.setVisible(choosing)
        self._again.setVisible(not (choosing or waiting or self._paired))
        self._done.setVisible(not choosing)
        self._help.setVisible(not choosing and not self._paired)
        self.fit()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._clock.stop()
        self._view, self._until, self._paired = PairingView(0.0), 0.0, ""
        self.closed.emit()
        super().closeEvent(event)
