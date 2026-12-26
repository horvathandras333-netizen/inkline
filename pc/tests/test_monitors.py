"""The chosen monitor is recognised by what it is, not by its number (D4)."""

import pytest

from inkline import monitors
from inkline.monitors import Monitor, MonitorId, choose, labels
from inkline.winapi import PixelRect

PATH = r"\\?\DISPLAY#{}#5&1a2b3c4d&0&UID{}#{{made-up}}"


def monitor(name, model, socket, x=0, *, primary=False, size=(2560, 1440), scale=1.0):
    path = PATH.format(model or "NONE", socket)
    return Monitor(MonitorId(path, model, name), PixelRect(x, 0, *size), scale, primary)


OLED = monitor("XG27AQDMG", "AUS27F2", 4355, primary=True)
ACER = monitor("VG270U P", "ACR06CF", 4353, -2560)
TV = monitor("LG TV SSCR2", "GSM82CD", 4352, -6656, size=(4096, 2160), scale=2.0)


def test_the_numbering_and_the_order_do_not_matter():
    """Windows lists them differently after one was off. Positions change too."""
    for order in ([OLED, ACER, TV], [TV, OLED, ACER], [ACER, TV, OLED]):
        assert choose(ACER.id, order) == (ACER, True)
    moved = ACER._replace(rect=PixelRect(2560, 0, 2560, 1440), primary=True)
    renumbered = [TV, moved, OLED._replace(primary=False)]
    assert choose(ACER.id, renumbered) == (moved, True)


def test_a_virtual_display_changes_nothing():
    virtual = monitor("", "", 9001, 2560, primary=True)
    now = [virtual, TV, OLED._replace(primary=False), ACER]
    assert choose(OLED.id, now).monitor.id == OLED.id
    assert choose(virtual.id, now) == (virtual, True)
    # Its empty model and name are no match for another nameless one.
    other = monitor("", "", 9002, primary=True)
    assert choose(virtual.id, [other, TV]) == (other, False)


def test_a_missing_monitor_is_stood_in_for_and_comes_back():
    without = [ACER, OLED]
    assert choose(TV.id, without) == (OLED, False)
    assert choose(TV.id, [*without, TV]) == (TV, True)
    assert choose(TV.id, []) == (None, False)


def test_another_socket_is_still_the_same_monitor():
    elsewhere = monitor("VG270U P", "ACR06CF", 4999, 2560)
    assert choose(ACER.id, [OLED, elsewhere]) == (elsewhere, True)
    # A driver that reports another product code still gives the name.
    renamed_model = monitor("VG270U P", "ACR0000", 4999, 2560)
    assert choose(ACER.id, [OLED, renamed_model]) == (renamed_model, True)


def test_two_of_one_model_are_told_apart_by_their_socket():
    left, right = monitor("VG270U P", "ACR06CF", 1), monitor("VG270U P", "ACR06CF", 2, 2560)
    assert choose(right.id, [left, right, OLED]) == (right, True)
    assert choose(left.id, [right, left, OLED]) == (left, True)
    # On a third socket nobody can say which one it was.
    unknown = monitor("VG270U P", "ACR06CF", 3).id
    assert choose(unknown, [left, right, OLED]) == (OLED, False)
    assert labels([left, right, OLED]) == [
        "VG270U P, 2560 × 1440 at 0, 0",
        "VG270U P, 2560 × 1440 at 2560, 0",
        "XG27AQDMG",
    ]


def test_without_a_choice_it_is_the_primary_monitor():
    assert choose(None, [TV, OLED, ACER]) == (OLED, True)
    assert choose(None, [TV, ACER]) == (TV, True)
    assert choose(None, []) == (None, True)


def test_the_real_monitors_are_listed():
    """Only reads. No window is opened."""
    found = monitors.connected()
    if not found:
        pytest.skip("no monitor is on")
    assert sum(m.primary for m in found) == 1
    assert len({m.id.path for m in found}) == len(found)
    for m in found:
        assert m.id.path.startswith("\\\\?\\DISPLAY#")
        assert m.id.model in m.id.path
        assert min(m.rect.width, m.rect.height) > 0
        assert 1.0 <= m.scale <= 5.0
        assert choose(m.id, found) == (m, True)
