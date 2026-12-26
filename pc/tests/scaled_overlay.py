"""Run by test_on_screen.py with QT_SCALE_FACTOR set, which Qt reads only at the start."""

import math
import sys

import numpy as np
from PySide6.QtWidgets import QApplication

import desktop
from desktop import BLEND_LEVELS
from inkline import config, inkfile, winapi
from inkline.protocol import Hover
from inkline.stage import Stage
from test_on_screen import RECORDING, picture, play

CAN_NOT_TELL = 2


def main() -> int:
    monitor = desktop.asus()
    application = QApplication(sys.argv[:1])
    application.setQuitOnLastWindowClosed(False)
    stage = Stage(config.load()[0])
    with desktop.backdrop(monitor.rect):
        if reason := desktop.backdrop_hidden(monitor.rect):
            print(reason)
            return CAN_NOT_TELL
        stage.overlay.cover(monitor)
        stage.overlay.show()
        scale = stage.overlay.devicePixelRatioF()
        print("scale", scale)
        play(stage, inkfile.read(RECORDING))
        wanted = picture(stage.document, monitor.rect.width, monitor.rect.height)
        worst = desktop.difference(monitor.rect, wanted)
        seen = desktop.grab(monitor.rect)
        rect = winapi.window_rect(int(stage.overlay.winId()))
        stage.receive(Hover(1, 0.25, 0.75, 0))
        with_ring = desktop.grab_when_changed(monitor.rect, seen)
        stage.overlay.close()
    room = math.ceil(scale) - 1
    assert rect.covers(monitor.rect), f"{rect} does not cover {monitor.rect}"
    assert rect.width - monitor.rect.width <= room, rect
    assert rect.height - monitor.rect.height <= room, rect
    assert worst <= BLEND_LEVELS, f"{worst} levels off"
    rows, columns = np.nonzero(np.abs(with_ring - seen).max(axis=2) > 40)
    centre = (columns.min() + columns.max() + 1) / 2, (rows.min() + rows.max() + 1) / 2
    assert np.hypot(centre[0] - 640, centre[1] - 1080) <= 1.5, f"ring at {centre}"
    size = columns.max() - columns.min() + 1
    hover = stage.overlay._hover
    ring = (hover.ring_size + hover.line_width + 2 * hover.edge_width) * scale
    assert abs(size - ring) <= 2, f"ring of {size} px instead of {ring}"
    print("same picture")
    return 0


if __name__ == "__main__":
    sys.exit(main())
