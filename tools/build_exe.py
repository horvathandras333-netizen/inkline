"""Builds the PC app as one folder, `dist/Inkline`, with `Inkline.exe` in it.

    python tools/build_exe.py [--work FOLDER]

`--work` is for the files that are only needed meanwhile, `build/` otherwise. The folder in
`dist/` is made anew, so no copy of it may run. Exit codes: 0 built, 1 not built.
"""

from __future__ import annotations

import argparse
import struct
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PC = ROOT / "pc"
sys.path[:0] = [str(ROOT / "tools"), str(PC)]

import PyInstaller.__main__  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

import verify  # noqa: E402
from inkline import look, tray  # noqa: E402

FONTS = look.FONT_FOLDERS[1]
LICENCES = ROOT / "android" / "app" / "src" / "main" / "assets" / "font-licences.txt"
VERSION_FILE = """\
VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}),
  kids=[
    StringFileInfo([StringTable('080904B0', [
      StringStruct('FileDescription', '{name}'),
      StringStruct('FileVersion', '{version}'),
      StringStruct('ProductName', '{name}'),
      StringStruct('ProductVersion', '{version}'),
      StringStruct('CompanyName', 'Artifex Works')])]),
    VarFileInfo([VarStruct('Translation', [0x0809, 1200])])
  ]
)
"""


def write_icon(path: Path) -> None:
    """The tray's icon as an .ico file, in all its sizes."""
    _application = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
    icon, pictures = tray.app_icon(), []
    for size in tray.ICON_SIZES:
        buffer = QBuffer()
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        assert icon.pixmap(size, size).toImage().save(buffer, "PNG")
        pictures.append(bytes(buffer.data()))
    at = 6 + 16 * len(pictures)
    entries = b""
    for size, data in zip(tray.ICON_SIZES, pictures, strict=True):
        side = size % 256  # 0 stands for 256.
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(data), at)
        at += len(data)
    path.write_bytes(struct.pack("<HHH", 0, 1, len(pictures)) + entries + b"".join(pictures))


def build(work: Path) -> Path:
    work.mkdir(parents=True, exist_ok=True)
    icon, version_file = work / "inkline.ico", work / "version.txt"
    write_icon(icon)
    version = tomllib.loads((PC / "pyproject.toml").read_text("utf-8"))["project"]["version"]
    numbers = (*map(int, version.split(".")), 0)
    version_file.write_text(
        VERSION_FILE.format(name=tray.NAME, version=version, numbers=numbers), "utf-8"
    )
    data = {
        PC / "config.toml": ".",
        LICENCES: "fonts",
        **{FONTS / name: "fonts" for name in look.FONT_FILES},
    }
    PyInstaller.__main__.run(
        [
            str(PC / "inkline" / "__main__.py"),
            f"--name={tray.NAME}",
            "--onedir",
            "--windowed",
            "--noconfirm",
            "--clean",
            "--log-level=WARN",
            f"--paths={PC}",
            f"--icon={icon}",
            f"--version-file={version_file}",
            f"--distpath={ROOT / 'dist'}",
            f"--workpath={work}",
            f"--specpath={work}",
            *(f"--add-data={source}:{target}" for source, target in data.items()),
        ]
    )
    return ROOT / "dist" / tray.NAME / f"{tray.NAME}.exe"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build dist/Inkline.")
    parser.add_argument("--work", type=Path, default=ROOT / "build")
    enough = verify.memory()
    if enough.state == verify.FAIL:
        print(enough.detail, file=sys.stderr)
        return 1
    exe = build(parser.parse_args().work)
    size = sum(each.stat().st_size for each in exe.parent.rglob("*") if each.is_file())
    print(f"built {exe}, {size / 2**20:.0f} MB with its folder")
    return 0


if __name__ == "__main__":
    sys.exit(main())
