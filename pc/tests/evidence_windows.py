"""Pictures of the tray menu and of every window that asks or tells something.

    python pc/tests/evidence_windows.py

Nothing appears on the screen: each window draws itself into a file in `evidence/pc/`. The
settings are the shipped ones, the names, the phones and the address are made up.
"""

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "pc"), str(ROOT / "pc" / "tests")]

from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402
from test_monitors import ACER, OLED  # noqa: E402

from inkline import config, firewall, look, problems, settings_window, usb  # noqa: E402
from inkline.app import Inkline  # noqa: E402
from inkline.notice_window import NoticeWindow  # noqa: E402
from inkline.pairing_window import PairingWindow  # noqa: E402
from inkline.server import PairingView  # noqa: E402
from inkline.settings_window import SettingsWindow  # noqa: E402

OUT = ROOT / "evidence" / "pc"
PC, ADDRESS = "Test PC", "192.168.1.10"


def save(widget: QWidget, name: str) -> None:
    widget.ensurePolished()
    path = OUT / f"{name}.png"
    widget.grab().save(str(path))
    print(f"{path.name}: {widget.width()} x {widget.height()}")


def main() -> int:
    application = QApplication(sys.argv[:1])
    assert look.load_fonts() == []
    settings_window.pc_name = lambda *_: PC
    usb.find_adb = lambda *_: r"C:\Android\platform-tools\adb.exe"
    settings, _ = config.load()

    inkline = Inkline(settings, lambda: [ACER, OLED])
    inkline.monitor = OLED
    inkline.tray.show_monitors([ACER, OLED], OLED)
    phones = [SimpleNamespace(name=name, phone_id=name) for name in ("S24 Ultra", "Tablet")]
    inkline.tray.show_phones(phones, "S24 Ultra", [ADDRESS])
    inkline.tray.show_state(inkline.session)
    menu = inkline.tray.menu
    menu.adjustSize()
    save(menu, "tray-menu")
    for action in menu.actions():
        if action.menu():
            action.menu().adjustSize()
            save(action.menu(), f"tray-menu-{action.text().split()[0].lower()}")

    window = SettingsWindow(Path(r"C:\Inkline\Inkline.exe"))
    window.start()
    save(window, "settings")
    window.edit("ghost", "seconds").setText("0")
    window.save()
    save(window, "settings-wrong-value")

    def notices(name: str, *shown: problems.Notice, title: str | None = None) -> None:
        window = NoticeWindow()
        window.tell(shown, *([title] if title else []))
        save(window, name)

    wall = problems.firewall_blocks(firewall.judge([], 47800, True, "Inkline.exe"))
    notices("error-port", problems.port_in_use(47800))
    notices("error-adb", problems.adb_missing(""))
    notices("error-firewall", wall)
    notices("error-hotkey", problems.hotkeys_taken(["Ctrl+Alt+Shift+H (show or hide the overlay)"]))
    connecting = problems.not_connecting([ADDRESS], lan=True, usb=True, firewall=None, adb=None)
    notices("help-phone", *connecting, title=problems.NOT_CONNECTING)

    pairing = PairingWindow(PC)
    pairing.start()
    pairing.show_addresses([ADDRESS])
    pairing.show_view(PairingView(170.0))
    save(pairing, "pairing-waiting")
    pairing.show_view(PairingView(160.0, False, "S24 Ultra", "012345", True))
    save(pairing, "pairing-code")
    inkline.stop()
    application.processEvents()
    return 0


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        os.environ[config.DATA_DIR_VARIABLE] = folder
        sys.exit(main())
