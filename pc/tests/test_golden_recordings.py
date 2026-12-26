"""Every `.ink` file in `fixtures/ink/`: read, written and drawn."""

import numpy as np
import pytest
from PySide6.QtGui import QColor, QImage

import golden
from inkline import inkfile, replay
from inkline.renderer import render

# Room for another Qt build's rounding. The same build gives 0. A line only 1 %
# too wide gives 1.5 to 2.4 levels per ink pixel, measured on these files.
LEVELS_PER_INK_PIXEL = 1.0
STRONG_DIFFERENCE = 48
STRONG_PIXELS = 20
SMOOTHING_ROOM_PX = 4

BAD = [path for path in golden.files("ink") if "error" in golden.load(path)]
GOOD = [path for path in golden.files("ink") if path not in BAD]


def pixels(image: QImage) -> np.ndarray:
    image = image.convertToFormat(QImage.Format.Format_RGBA8888)
    data = np.frombuffer(image.constBits(), np.uint8)
    return data.reshape(image.height(), image.width(), 4).astype(int)


def is_ink(image: np.ndarray, background: QColor) -> np.ndarray:
    return np.abs(image - np.array(background.getRgb())).max(axis=2) > 24


@pytest.mark.parametrize("path", GOOD, ids=golden.name)
def test_recording(path):
    note = golden.load(path)
    data = path.with_suffix(".ink").read_bytes()
    recording = inkfile.from_bytes(data)
    assert len(recording.records) == note["records"]
    assert (recording.problem is None) == ("problem" not in note)
    assert note.get("problem", "") in (recording.problem or "")
    written = inkfile.to_bytes(recording.header, recording.records)
    assert data.startswith(written)
    assert recording.problem or written == data
    times = [record.t_ns for record in recording.records]
    assert times == sorted(times)
    assert times[0] >= recording.header.start_t_ns


@pytest.mark.parametrize("path", GOOD, ids=golden.name)
def test_picture(path):
    note = golden.load(path)
    recording = inkfile.read(path.with_suffix(".ink"))
    document = replay.to_document(recording)
    assert [s.begin.stroke_id for s in document.visible()] == [int(i, 16) for i in note["visible"]]
    height, background = note["height"], QColor(note["background"])
    width = round(recording.header.aspect * height)
    image = pixels(render(document, width, height, background))
    ink = is_ink(image, background)
    assert ink.any(), "the picture is blank"

    # Places worked out by hand. They don't depend on the reference picture.
    radius = note.get("probe_radius", 0)
    for x, y, expected in note["probes"]:
        column, row = int(x * width), int(y * height)
        around = ink[row - radius : row + radius + 1, column - radius : column + radius + 1]
        assert around.any() == (expected == "ink"), f"{expected} expected at {x}, {y}"

    # The ink reaches as far as the samples do, and no further.
    strokes = document.visible()
    xs = np.array([s.x * width for stroke in strokes for s in stroke.samples])
    ys = np.array([s.y * height for stroke in strokes for s in stroke.samples])
    room = max(s.begin.max_width for s in strokes) * height / 2 + SMOOTHING_ROOM_PX
    rows, columns = np.nonzero(ink)
    for found, wanted, size in ((columns, xs, width), (rows, ys, height)):
        assert abs(found.min() - np.clip(wanted.min(), 0, size - 1)) <= room
        assert abs(found.max() - np.clip(wanted.max(), 0, size - 1)) <= room

    reference = pixels(QImage(str(path.with_suffix(".png"))))
    assert reference.shape == image.shape
    difference = np.abs(image - reference).max(axis=2)
    assert difference.sum() <= LEVELS_PER_INK_PIXEL * ink.sum()
    assert (difference > STRONG_DIFFERENCE).sum() <= STRONG_PIXELS


@pytest.mark.parametrize("path", BAD, ids=golden.name)
def test_unusable_recording(path, capsys, tmp_path):
    recording = path.with_suffix(".ink")
    with pytest.raises(inkfile.InkFileError, match=golden.load(path)["error"]):
        inkfile.read(recording)
    assert replay.main([str(recording), "--png", str(tmp_path / "out.png")]) == 1
    assert golden.load(path)["error"] in capsys.readouterr().err


def test_damage_in_the_middle_keeps_what_came_before():
    data = bytearray((golden.FIXTURES / "ink" / "dots.ink").read_bytes())
    whole = inkfile.from_bytes(bytes(data))
    second_record = 28 + 12 + 42
    for at, value in ((second_record, 0), (second_record + 3, 0x7F), (second_record + 26, 9)):
        broken = bytes(data[:at]) + bytes([value]) + bytes(data[at + 1 :])
        recording = inkfile.from_bytes(broken)
        assert recording.records == whole.records[:1]
        assert "damaged" in recording.problem


def test_replay_saves_a_transparent_picture(tmp_path):
    out = tmp_path / "out.png"
    recording = golden.FIXTURES / "ink" / "pressure_ramp.ink"
    assert replay.main([str(recording), "--png", str(out), "--height", "360"]) == 0
    image = pixels(QImage(str(out)))
    assert image.shape == (360, 640, 4)
    assert image[0, 0, 3] == 0
    assert image[180, 320, 3] == 255
