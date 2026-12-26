"""Makes the pictures and figures in `evidence/pc/`. Run by hand, not by pytest:

    python pc/tests/evidence_overlay.py

It shows the overlay on the ASUS for about 40 seconds, always over a plain
window of its own. Look at each picture before it is committed.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "pc"))

import numpy as np  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

import desktop  # noqa: E402
from desktop import BLEND_LEVELS  # noqa: E402
from inkline import app as app_module  # noqa: E402
from inkline import config, inkfile, replay, winapi  # noqa: E402
from inkline.overlay import TITLE  # noqa: E402
from inkline.replay import Player  # noqa: E402
from inkline.stage import Stage  # noqa: E402
from inkline.tray import app_icon  # noqa: E402
from test_on_screen import picture  # noqa: E402

OUT = ROOT / "evidence" / "pc"
INK = ROOT / "fixtures" / "ink"
HOLD_S = 0.8
ROUNDS = 3  # All of them go into the report, also a slow one.
LARGEST_EXTRA_PX = 60
LIMIT_S = 180


def save(pixels: np.ndarray, name: str) -> None:
    data = pixels.astype(np.uint8).tobytes()
    height, width = pixels.shape[:2]
    QImage(data, width, height, 3 * width, QImage.Format.Format_RGB888).save(str(OUT / name))
    print("saved", OUT / name, f"{width} x {height}")


def replayed(monitor, name: str) -> dict:
    """The replay command at its real speed, with a screenshot after the last stroke."""
    recording = inkfile.read(INK / f"{name}.ink")
    length = Player(recording).elapsed_at(recording.records[-1].t_ns) * 1e-9
    seen = []
    after = round((length + HOLD_S * 0.75) * 1000)
    QTimer.singleShot(after, lambda: seen.append(desktop.grab(monitor.rect)))
    printed = io.StringIO()
    # One for each replay, because Qt closes every window when an app quits.
    with desktop.backdrop(monitor.rect), contextlib.redirect_stdout(printed):
        assert replay.main([str(INK / f"{name}.ink")]) == 0
    print(printed.getvalue().rstrip())
    wanted = picture(replay.to_document(recording), monitor.rect.width, monitor.rect.height)
    off = int(np.abs(seen[0] - wanted).max())
    if off > BLEND_LEVELS:
        # Nothing is saved: what covers our window may be private.
        raise SystemExit(f"{name}: the screen is {off} levels away from the wanted picture")
    save(seen[0], f"overlay-{name}-finished.png")
    figures = {
        what: {"p50_ms": float(p50), "p95_ms": float(p95)}
        for what, p50, p95 in re.findall(
            r"^(.+): p50 ([\d.]+) ms, p95 ([\d.]+) ms$", printed.getvalue(), re.MULTILINE
        )
    }
    return {"largest_difference_from_the_wanted_picture": off} | figures


def stopped_at(monitor, settings, name: str, moments: dict[str, float]) -> None:
    """Pictures from the middle of a recording, stopped at these seconds."""
    player = Player(inkfile.read(INK / f"{name}.ink"))
    stage = Stage(settings)
    with desktop.backdrop(monitor.rect):
        stage.overlay.cover(monitor)
        stage.overlay.show()
        for shot, at in moments.items():
            for record in player.advance_to(round(at * 1e9)):
                stage.receive(record.message)
            desktop.pump(0.1)
            pixels = desktop.grab(monitor.rect)
            wanted = picture(stage.document, monitor.rect.width, monitor.rect.height)
            ink = np.abs(wanted - wanted[0, 0]).max(axis=2) > 0
            for step in (-2, -1, 1, 2):  # The edges of a live line differ a little.
                ink |= np.roll(ink, step, axis=0) | np.roll(ink, step, axis=1)
            other = (np.abs(pixels - wanted).max(axis=2) > BLEND_LEVELS) & ~ink
            print(name, shot, "pixels beside the finished ink:", int(other.sum()))
            # That can only be the ring and the tail of the live line.
            rows, columns = np.nonzero(other)
            if other.any() and max(np.ptp(rows), np.ptp(columns)) > LARGEST_EXTRA_PX:
                raise SystemExit(f"{name}: something else is on the screen")
            save(pixels, f"overlay-{name}-{shot}.png")
        stage.overlay.close()


def tray_app(monitor) -> dict:
    """The app as `python -m inkline` starts it, with its menu and a second start."""
    found = {}

    def look() -> None:
        overlay = next(w for w in QApplication.topLevelWidgets() if w.windowTitle() == TITLE)
        window = int(overlay.winId())
        found["overlay_covers"] = list(winapi.window_rect(window))
        found["overlay_styles"] = hex(winapi.ex_style(window))
        found["hidden_from_capture"] = winapi.hidden_from_capture(window)
        found["dpi_awareness"] = desktop.dpi_awareness(window)
        found["scale"] = overlay.devicePixelRatioF()
        found["notification_state"] = desktop.notifications_state()
        second = subprocess.run(
            [sys.executable, "-m", "inkline"],
            cwd=ROOT / "pc",
            capture_output=True,
            text=True,
            timeout=60,
        )
        found["second_start"] = [second.returncode, second.stderr.strip()]
        for inkline in made:
            menu = inkline.tray.menu
            for part, widget in (("menu", menu), ("monitors", menu.actions()[0].menu())):
                widget.adjustSize()
                QWidget.grab(widget).save(str(OUT / f"tray-{part}.png"))
        QApplication.quit()

    made = []
    original = app_module.Inkline.start

    def start(self) -> None:
        made.append(self)
        original(self)

    app_module.Inkline.start = start
    QTimer.singleShot(700, look)
    try:
        # Nothing on the LAN, and not the port of a copy that somebody uses.
        assert app_module.main(["--loopback", "--no-mdns", "--port", "0"]) == 0
    finally:
        app_module.Inkline.start = original
    assert found, "the app was never looked at"
    return found


def main() -> int:
    monitor = desktop.asus()
    if reason := desktop.out_of_reach():
        print(f"Nothing can be shown: {reason}")
        return 1
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        os.environ[config.DATA_DIR_VARIABLE] = folder
        config.save_setting("replay", "hold_s", HOLD_S)
        config.save_settings("monitor", monitor.id._asdict())
        config.save_setting("usb", "enabled", False)
        application = QApplication(sys.argv[:1])
        application.setQuitOnLastWindowClosed(False)
        before = desktop.display_settings()
        report = {"monitor": monitor.name, "size": monitor.rect[2:], "scale": monitor.scale}
        report["replay"] = {
            name: [replayed(monitor, name) for _ in range(ROUNDS)]
            for name in ("fast_curves", "pressure_ramp", "hover_and_erase")
        }
        settings = config.load()[0]
        stopped_at(monitor, settings, "fast_curves", {"drawing": 1.6})
        stopped_at(monitor, settings, "hover_and_erase", {"hovering": 0.15, "erasing": 1.6})
        report["tray_app"] = tray_app(monitor)
        report["display_settings_unchanged"] = desktop.display_settings() == before
    app_icon().pixmap(256, 256).save(str(OUT / "tray-icon.png"))
    text = json.dumps(report, indent=2)
    (OUT / "overlay.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)
    return 0


if __name__ == "__main__":
    with desktop.time_limit(LIMIT_S):
        sys.exit(main())
