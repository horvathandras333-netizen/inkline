"""Saving the drawing as a PNG, and putting it on the clipboard."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QGuiApplication, QImage


def save(image: QImage, folder: str, now: datetime | None = None) -> Path:
    """Write a new file and never over another one. Raises OSError if that fails."""
    place = Path(os.path.expandvars(folder))
    place.mkdir(parents=True, exist_ok=True)
    data = _png(image)
    name = f"Inkline {now or datetime.now():%Y-%m-%d %H.%M.%S}"
    number = 1
    while True:
        path = place / (f"{name}.png" if number == 1 else f"{name} ({number}).png")
        try:
            file = path.open("xb")
        except FileExistsError:
            number += 1
            continue
        try:
            with file:
                file.write(data)
        except OSError:
            path.unlink(missing_ok=True)  # Only a part of it is there.
            raise
        return path


def problem(error: OSError) -> str:
    return (
        f"The picture couldn't be saved ({error.strerror or error}). "
        "Check the folder for pictures in Settings."
    )


def copy(image: QImage) -> bool:
    """Put it on the clipboard. False if another program keeps the clipboard to itself."""
    clipboard = QGuiApplication.clipboard()
    clipboard.setImage(image)
    return clipboard.ownsClipboard()


def _png(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise OSError("the picture can't be turned into a PNG")
    return bytes(buffer.data())
