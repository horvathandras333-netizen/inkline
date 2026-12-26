"""Writes the golden files in `fixtures/`.

    python tools/make_fixtures.py            write them
    python tools/make_fixtures.py --check    compare them with what is there

The message bytes are packed here, straight from the tables in PROTOCOL.md, and
not with `inkline.protocol`, so an error in the app's encoder can't get into the
golden files. Only the smoothed points and the reference pictures come from the
app's own code: Kotlin calculates the points again by itself, and the pictures
are also tested against the probes written by hand below.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import struct
import sys
from itertools import pairwise
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
sys.path.insert(0, str(ROOT / "pc"))

MAX_U64 = 2**64 - 1
START_NS = 5_000_000_000_000
GHOST_INK = 1
STEP_NS = 4_166_667  # 240 samples a second
ASPECT = struct.unpack("<f", struct.pack("<f", 16 / 9))[0]
WHITE = [242, 240, 234, 255]
ORANGE = [255, 91, 53, 255]
BLUE_SEE_THROUGH = [135, 150, 255, 128]
SMALL, MEDIUM, LARGE = 0.0025, 0.005, 0.01


def f32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


# --- Messages -----------------------------------------------------------------


def begin(seq, stroke_id, *, flags=0, colour=WHITE, width=MEDIUM, **changes):
    fields = {
        "seq": seq,
        "stroke_id": hex(stroke_id),
        "flags": flags,
        "colour": colour,
        "min_width": f32(width * 0.25),
        "max_width": f32(width),
        "pressure_curve": f32(0.7),
        "min_cutoff_hz": 3.0,
        "beta": 30.0,
        "d_cutoff_hz": 10.0,
    } | changes
    numbers = list(fields.values())[4:]
    data = struct.pack("<BIQB4B6f", 1, seq, stroke_id, flags, *colour, *numbers)
    return data, {"message": "STROKE_BEGIN", "type": 1, "fields": fields}


def samples(seq, stroke_id, items, *, flags=0):
    items = [[t, *map(f32, numbers), bits] for t, *numbers, bits in items]
    data = struct.pack("<BIBQH", 2, seq, flags, stroke_id, len(items))
    data += b"".join(struct.pack("<q5fB", *item) for item in items)
    fields = {
        "seq": seq,
        "stroke_id": hex(stroke_id),
        "flags": flags,
        "samples": [[str(item[0]), *item[1:]] for item in items],
    }
    return data, {"message": "SAMPLES", "type": 2, "fields": fields}


def end(seq, stroke_id, sample_count, t_ns):
    data = struct.pack("<BIQIq", 3, seq, stroke_id, sample_count, t_ns)
    fields = {
        "seq": seq,
        "stroke_id": hex(stroke_id),
        "sample_count": sample_count,
        "t_ns": str(t_ns),
    }
    return data, {"message": "STROKE_END", "type": 3, "fields": fields}


def hover(t_ns, x, y, *, flags=0):
    x, y = f32(x), f32(y)
    data = struct.pack("<BqffB", 4, t_ns, x, y, flags)
    fields = {"t_ns": str(t_ns), "x": x, "y": y, "flags": flags}
    return data, {"message": "HOVER", "type": 4, "fields": fields}


def hover_exit(t_ns):
    data = struct.pack("<Bq", 5, t_ns)
    return data, {"message": "HOVER_EXIT", "type": 5, "fields": {"t_ns": str(t_ns)}}


def erase(seq, action_id, stroke_ids, *, name="ERASE", number=0x20):
    data = struct.pack(
        f"<BIQH{len(stroke_ids)}Q", number, seq, action_id, len(stroke_ids), *stroke_ids
    )
    fields = {
        "seq": seq,
        "action_id": hex(action_id),
        "stroke_ids": [hex(stroke_id) for stroke_id in stroke_ids],
    }
    return data, {"message": name, "type": number, "fields": fields}


def clear(seq, action_id, stroke_ids):
    return erase(seq, action_id, stroke_ids, name="CLEAR", number=0x23)


def undo(seq, action_id, revision, *, name="UNDO", number=0x21):
    data = struct.pack("<BIQI", number, seq, action_id, revision)
    fields = {"seq": seq, "action_id": hex(action_id), "revision": revision}
    return data, {"message": name, "type": number, "fields": fields}


def redo(seq, action_id, revision):
    return undo(seq, action_id, revision, name="REDO", number=0x22)


def action_states(states):
    """[action_id, revision, undone]"""
    data = struct.pack("<BH", 0x24, len(states))
    data += b"".join(struct.pack("<QIB", *state) for state in states)
    rows = [[hex(action_id), revision, undone] for action_id, revision, undone in states]
    return data, {"message": "ACTION_STATES", "type": 0x24, "fields": {"states": rows}}


KINDS = {"u8": "B", "flag": "B", "u16": "H", "u32": "I", "u64": "Q", "i64": "q", "f32": "f"}


def plain(name, number, *fields):
    """A message whose fields follow each other: (kind of PROTOCOL.md 2, name, value)."""
    data, noted = bytes([number]), {}
    for kind, field, value in fields:
        noted[field] = value
        if kind == "text":
            data += bytes([len(value.encode())]) + value.encode()
        elif kind.startswith("hex"):
            assert len(value) == 2 * int(kind[3:])
            data += bytes.fromhex(value)
        elif kind == "colour":
            data += bytes(value)
        else:
            data += struct.pack("<" + KINDS[kind], value)
            if kind == "f32":
                noted[field] = f32(value)
            elif kind == "u64":
                noted[field] = hex(value)
            elif kind == "i64":
                noted[field] = str(value)
    return data, {"message": name, "type": number, "fields": noted}


def control_messages():
    """The good messages of PROTOCOL.md 9 to 11. name -> (bytes, JSON)"""

    def state(mode, shown, ghost, hud, *numbers):
        names = ("ghost_seconds", "max_width_small", "max_width_medium", "max_width_large")
        names += ("min_width_ratio", "pressure_curve", "min_cutoff_hz", "beta", "d_cutoff_hz")
        return plain(
            "STATE", 0x47, ("u8", "mode", mode), ("flag", "overlay_shown", shown),
            ("flag", "ghost", ghost), ("flag", "hud", hud),
            *(("f32", name, number) for name, number in zip(names, numbers, strict=True)),
        )  # fmt: skip

    def hello(drawing_id, name):
        return plain(
            "HELLO", 0x60, ("u16", "version", 1), ("hex16", "phone_id", PHONE_ID),
            ("hex32", "token", TOKEN), ("u64", "drawing_id", drawing_id), ("text", "name", name),
        )  # fmt: skip

    def welcome(known, last_seq, name):
        return plain(
            "WELCOME", 0x61, ("u16", "version", 1), ("flag", "known", known),
            ("u32", "last_seq", last_seq), ("text", "name", name),
        )  # fmt: skip

    def pong(ping_id, sent, received, answered):
        return plain(
            "PONG", 0x65, ("u32", "ping_id", ping_id), ("i64", "sent_ns", sent),
            ("i64", "received_ns", received), ("i64", "answered_ns", answered),
        )  # fmt: skip

    stats = [("f32", "request_p50", 7.5), ("f32", "request_p95", 18.25)]
    stats += [("f32", "paint_p50", 8.1), ("f32", "paint_p95", 20.0), ("f32", "clock_error", 0.4)]
    return {
        "undo": undo(9, 0x1122334455667788, 1),
        "undo_limits": undo(2**32 - 1, MAX_U64, 2**32 - 1),
        "redo": redo(10, 0x1122334455667788, 2),
        "clear": clear(11, 0xC1EA, [0x1122334455667788, MAX_U64]),
        "clear_told_again": clear(0, 0xC1EA, [1]),
        "action_states": action_states([[0x1122334455667788, 2, False], [MAX_U64, 1, True]]),
        "action_states_none": action_states([]),
        "action_states_full": action_states(
            [[(i * 0x0101010101010101) & MAX_U64, i, i % 2 == 1] for i in range(1, 1025)]
        ),
        "tool_state": plain(
            "TOOL_STATE", 0x40, ("u8", "size", 2), ("colour", "colour", [255, 91, 53, 255])
        ),
        "ghost_on": plain("GHOST", 0x41, ("flag", "on", True)),
        "ghost_off": plain("GHOST", 0x41, ("flag", "on", False)),
        "mode_overlay": plain("MODE", 0x42, ("u8", "mode", 0)),
        "mode_board": plain("MODE", 0x42, ("u8", "mode", 1)),
        "overlay_hide": plain("OVERLAY", 0x43, ("flag", "shown", False)),
        "overlay_show": plain("OVERLAY", 0x43, ("flag", "shown", True)),
        "save_png": plain("SAVE_PNG", 0x44, ("u8", "step", 0)),
        "save_png_saved": plain("SAVE_PNG", 0x44, ("u8", "step", 1)),
        "save_png_failed": plain("SAVE_PNG", 0x44, ("u8", "step", 2)),
        "hud_on": plain("HUD", 0x45, ("flag", "on", True)),
        "target": plain("TARGET", 0x46, ("f32", "aspect", 21 / 9)),
        "state": state(
            0, True, False, True, 3.0, SMALL, MEDIUM, LARGE, 0.25, 0.7, 3.0, 30.0, 10.0
        ),
        "state_board_limits": state(1, False, True, False, 0, 1e-6, 0.1, 1, 0, 0.1, 0.5, 0, 0.5),
        "hello": hello(0xD4A8, "Galaxy S24 Ultra"),
        "hello_no_name_max_id": hello(MAX_U64, ""),
        "welcome": welcome(True, 4711, "STUDIO-PC"),
        "welcome_unknown_long_name": welcome(False, 0, "é" * 32),
        "refused": plain("REFUSED", 0x62, ("u8", "reason", 1), ("u16", "version", 1)),
        "refused_unknown_reason": plain(
            "REFUSED", 0x62, ("u8", "reason", 200), ("u16", "version", 65535)
        ),
        "ack": plain("ACK", 0x63, ("u32", "seq", 2**32 - 1)),
        "ping": plain("PING", 0x64, ("u32", "ping_id", 12), ("i64", "sent_ns", 987_654_321_000)),
        "pong": pong(12, 987_654_321_000, START_NS, START_NS + 25_000),
        "stats": plain("STATS", 0x66, ("u32", "count", 2400), *stats),
        "pair_start": plain(
            "PAIR_START", 0x80, ("u16", "version", 1), ("hex16", "phone_id", PHONE_ID),
            ("hex32", "commit", pairing_example()["commit"]), ("text", "name", "Galaxy S24 Ultra"),
        ),
        "pair_nonce": plain("PAIR_NONCE", 0x81, ("hex16", "nonce", NONCE_B)),
        "pair_reveal": plain("PAIR_REVEAL", 0x82, ("hex16", "nonce", NONCE_A)),
        "pair_confirm": plain("PAIR_CONFIRM", 0x83),
        "pair_result": plain(
            "PAIR_RESULT", 0x84, ("hex32", "token", TOKEN), ("text", "name", "STUDIO-PC")
        ),
    }  # fmt: skip


# Made up, and used nowhere else.
PHONE_ID = "00112233445566778899aabbccddeeff"
NONCE_A = "a0a1a2a3a4a5a6a7a8a9aaabacadaeaf"
NONCE_B = "b0b1b2b3b4b5b6b7b8b9babbbcbdbebf"
CERT_FP = "f0" * 32
TOKEN = "0123456789abcdef" * 4


def pairing_example():
    """The numbers of PROTOCOL.md 11, worked out here from its text."""
    commit = hashlib.sha256(f"inkline-commit-v1:{NONCE_A}:{PHONE_ID}".encode())
    digest = hashlib.sha256(f"inkline-pair-v1:{PHONE_ID}:{CERT_FP}:{NONCE_A}:{NONCE_B}".encode())
    return {
        "phone_id": PHONE_ID,
        "nonce_a": NONCE_A,
        "nonce_b": NONCE_B,
        "cert_fp": CERT_FP,
        "commit": commit.hexdigest(),
        "code": f"{int.from_bytes(digest.digest()[:4], 'big') % 1_000_000:06}",
    }


def message_files():
    """name -> (bytes, JSON)"""
    one = [[START_NS, 0.25, 0.75, 0.5, 0.3, -1.2, 1]]
    three = [
        [START_NS + STEP_NS, 0.251, 0.749, 0.55, 0.31, -1.19, 0],
        [START_NS + STEP_NS, 0.252, 0.748, 0.6, 0.32, -1.18, 4],
        [START_NS + 2 * STEP_NS, 0.253, 0.747, 0.0, 0.33, -1.17, 2],
    ]
    outside = [
        [2**63 - 1, -0.5, 1.75, 1.25, math.pi / 2, math.pi, 0],
        [2**63 - 1, 3.0, -2.0, 0, 0, 0, 2],
    ]
    full = [
        [START_NS + i * STEP_NS, i / 256, 1 - i / 256, i / 255, 0.5, -0.5, i % 8]
        for i in range(256)
    ]
    good = {
        "stroke_begin": begin(1, 0x1122334455667788),
        "stroke_begin_ghost_max_id": begin(
            2**32 - 1,
            MAX_U64,
            flags=1,
            colour=[1, 2, 3, 4],
            width=LARGE,
            min_width=0.0,
            beta=0.0,
        ),
        "samples_empty": samples(2, 0x1122334455667788, []),
        "samples_one": samples(2, 0x1122334455667788, one),
        "samples_same_time": samples(3, 0x1122334455667788, three),
        "samples_queued_outside": samples(4, MAX_U64, outside, flags=1),
        "samples_full": samples(5, 0x8000000000000000, full),
        "stroke_end": end(4, 0x1122334455667788, 4, START_NS + 2 * STEP_NS),
        "stroke_end_limits": end(2**32 - 1, MAX_U64, 2**32 - 1, 2**63 - 1),
        "hover": hover(START_NS, 0.5, 0.25),
        "hover_erasing_outside": hover(START_NS + 1, -0.125, 1.5, flags=1),
        "hover_unlisted_flags": hover(START_NS, 0.5, 0.25, flags=0x81),
        "hover_exit": hover_exit(START_NS + 2),
        "erase": erase(6, 0xAABBCCDDEEFF0011, [0x1122334455667788, MAX_U64]),
        "erase_nothing": erase(7, 1, []),
        "erase_full": erase(
            8, MAX_U64, [(i * 0x0101010101010101) & MAX_U64 for i in range(1, 257)]
        ),
    }
    good |= control_messages()
    files = {name: (data, note) for name, (data, note) in good.items()}
    unknown = bytes([0xEE, 1, 2, 3])
    files["unknown_type"] = (
        unknown,
        {"message": "UNKNOWN", "type": 0xEE, "fields": {}},
    )

    begin_data, samples_data = good["stroke_begin"][0], good["samples_same_time"][0]
    nan, too_many = struct.pack("<f", math.nan), struct.pack("<H", 257)
    bad = {
        "empty": (b"", "empty frame"),
        "begin_cut_off": (begin_data[:-1], "one byte short"),
        "begin_too_long": (begin_data + b"\0", "one byte too many"),
        "begin_zero_width": (begin_data[:18] + bytes(8) + begin_data[26:], "max_width is 0"),
        "begin_min_above_max": (
            begin_data[:18] + struct.pack("<ff", 0.02, 0.01) + begin_data[26:],
            "min_width is above max_width",
        ),
        "begin_zero_cutoff": (begin_data[:30] + bytes(4) + begin_data[34:], "min_cutoff_hz is 0"),
        "begin_width_nan": (begin_data[:22] + nan + begin_data[26:], "max_width is NaN"),
        "begin_zero_curve": (begin_data[:26] + bytes(4) + begin_data[30:], "pressure_curve is 0"),
        "begin_negative_beta": (
            begin_data[:34] + struct.pack("<f", -1) + begin_data[38:],
            "beta is below 0",
        ),
        "begin_zero_d_cutoff": (begin_data[:38] + bytes(4), "d_cutoff_hz is 0"),
        "end_cut_off": (good["stroke_end"][0][:-1], "one byte short"),
        "hover_exit_too_long": (good["hover_exit"][0] + b"\0", "one byte too many"),
        "samples_head_cut_off": (samples_data[:10], "cut off inside the head"),
        "samples_cut_off": (samples_data[:-5], "cut off inside the last sample"),
        "samples_count_too_low": (
            samples_data[:14] + b"\2\0" + samples_data[16:],
            "count says 2, there are 3",
        ),
        "samples_nan": (samples_data[:24] + nan + samples_data[28:], "the first x is NaN"),
        "samples_over_limit": (
            samples_data[:14] + too_many + samples_data[16:45] * 257,
            "257 samples",
        ),
        "hover_infinite": (
            good["hover"][0][:9] + struct.pack("<f", math.inf) + good["hover"][0][13:],
            "x is infinite",
        ),
        "erase_cut_off": (good["erase"][0][:-1], "cut off inside the last ID"),
        "erase_over_limit": (good["erase"][0][:13] + too_many + bytes(8 * 257), "257 IDs"),
        "undo_cut_off": (good["undo"][0][:-1], "one byte short"),
        "undo_revision_0": (good["undo"][0][:13] + bytes(4), "revision is 0"),
        "clear_over_limit": (good["clear"][0][:13] + too_many + bytes(8 * 257), "257 IDs"),
        "states_cut_off": (good["action_states"][0][:-1], "cut off inside the last state"),
        "states_over_limit": (
            b"\x24" + struct.pack("<H", 1025) + bytes(13 * 1025), "1025 states",
        ),
        "states_undone_2": (good["action_states"][0][:-1] + b"\2", "a flag is 2"),
        "tool_size_3": (b"\x40\3" + bytes(4), "size is 3"),
        "ghost_2": (b"\x41\2", "a flag is 2"),
        "ghost_empty": (b"\x41", "one byte short"),
        "mode_2": (b"\x42\2", "mode is 2"),
        "save_png_3": (b"\x44\3", "step is 3"),
        "target_zero": (b"\x46" + bytes(4), "aspect is 0"),
        "target_nan": (b"\x46" + nan, "aspect is NaN"),
        "state_zero_width": (
            good["state"][0][:13] + bytes(4) + good["state"][0][17:], "a width is 0",
        ),
        "state_ratio_above_1": (
            good["state"][0][:21] + struct.pack("<f", 1.5) + good["state"][0][25:],
            "min_width_ratio is 1.5",
        ),
        "state_negative_seconds": (
            good["state"][0][:5] + struct.pack("<f", -1) + good["state"][0][9:],
            "ghost_seconds is below 0",
        ),
        "hello_cut_off": (good["hello"][0][:-1], "the name is shorter than its length"),
        "hello_too_long": (good["hello"][0] + b"x", "the name is longer than its length"),
        "hello_head_cut_off": (good["hello"][0][:40], "cut off inside the token"),
        "hello_name_65": (good["hello"][0][:59] + b"\x41" + b"x" * 65, "a name of 65 bytes"),
        "hello_name_not_utf8": (good["hello"][0][:59] + b"\1\xff", "the name isn't UTF-8"),
        "stats_infinite": (
            good["stats"][0][:5] + struct.pack("<f", math.inf) + good["stats"][0][9:],
            "request_p50 is infinite",
        ),
        "pair_nonce_cut_off": (good["pair_nonce"][0][:-1], "one byte short"),
        "pair_confirm_too_long": (b"\x83\0", "one byte too many"),
    }  # fmt: skip
    for name, (data, error) in bad.items():
        files[f"bad_{name}"] = (data, {"message": "MALFORMED", "error": error})
    return files


# --- Pen movements ------------------------------------------------------------


def movement(path, seconds, *, pressure=lambda u: 0.6, start_ns=START_NS):
    """Samples along `path`, a function from 0..1 to (x, y)."""
    count = max(1, round(seconds * 1e9 / STEP_NS))
    items = []
    for i in range(count + 1):
        u = i / count
        flags = (1 if i == 0 else 0) | (2 if i == count else 0)
        items.append([start_ns + i * STEP_NS, *path(u), pressure(u), 0.4, 0.8, flags])
    return items


def straight(x0, y0, x1, y1):
    return lambda u: (x0 + (x1 - x0) * u, y0 + (y1 - y0) * u)


def loops(cx, cy, radius, turns, drift):
    """Round loops in target heights, moving right by `drift` widths."""

    def path(u):
        angle = 2 * math.pi * turns * u
        return cx + drift * u + radius * math.cos(angle) / ASPECT, cy + radius * math.sin(angle)

    return path


class Recording:
    """Builds the bytes of a `.ink` file."""

    def __init__(self, start_ns=START_NS, version=1, aspect=ASPECT):
        self.data = b"INKL" + struct.pack("<HHfqq", version, 0, aspect, start_ns, 1_797_984_000_000)
        self.count = 0
        self.seq = 0

    def add(self, t_ns, built):
        data, _ = built
        self.data += struct.pack("<Iq", len(data), t_ns) + data
        self.count += 1

    def next_seq(self):
        self.seq += 1
        return self.seq

    def stroke(self, stroke_id, items, *, per_event=2, **look):
        self.add(items[0][0], begin(self.next_seq(), stroke_id, **look))
        for i in range(0, len(items), per_event):
            batch = items[i : i + per_event]
            self.add(batch[-1][0], samples(self.next_seq(), stroke_id, batch))
        self.add(items[-1][0], end(self.next_seq(), stroke_id, len(items), items[-1][0]))
        return items[-1][0]


# --- Shared scenarios ---------------------------------------------------------


def smoothing_files():
    """name -> JSON"""
    from inkline import smoothing
    from inkline.protocol import decode

    noise = random.Random(7)
    writing = loops(0.3, 0.5, 0.03, 3, 0.08)

    def shaky(u):
        x, y = writing(u)
        return x + noise.gauss(0, 0.0003), y + noise.gauss(0, 0.0004)

    still = [[START_NS + i * STEP_NS, 0.5, 0.5, i / 24, 0, 0, 0] for i in range(25)]
    batch = movement(straight(0.1, 0.1, 0.2, 0.3), 0.05)
    for i, item in enumerate(batch):
        item[0] = START_NS + (i // 4) * 4 * STEP_NS
    cases = {
        "dot_one_sample": ([[START_NS, 0.5, 0.5, 0.5, 0, 0, 3]], {}),
        "dot_pressed_harder": (still, {"width": LARGE}),
        "two_samples": (movement(straight(0.5, 0.5, 0.52, 0.5), 0.004), {}),
        "long_jumps": (movement(straight(0.0, 0.0, 1.0, 1.0), 0.02), {}),
        "writing_shaky": (
            movement(shaky, 0.5, pressure=lambda u: 0.3 + 0.4 * math.sin(9 * u) ** 2),
            {},
        ),
        "batches_with_one_time": (batch, {}),
        "sharp_corner": (
            movement(straight(0.2, 0.2, 0.3, 0.2), 0.05)
            + movement(straight(0.3, 0.2, 0.2, 0.21), 0.05, start_ns=START_NS + 13 * STEP_NS),
            {"width": SMALL},
        ),
        "pressure_out_of_range": (
            movement(straight(0.4, 0.4, 0.45, 0.4), 0.05, pressure=lambda u: 2 * u - 0.5),
            {"beta": 0.0, "min_width": 0.0},
        ),
        "loops_on_21_9": (movement(loops(0.3, 0.5, 0.1, 2, 0.1), 0.3), {"aspect": f32(21 / 9)}),
        "loops_on_4_3": (movement(loops(0.3, 0.5, 0.1, 2, 0.1), 0.3), {"aspect": f32(4 / 3)}),
    }
    files = {}
    for name, (items, look) in cases.items():
        aspect = look.pop("aspect", ASPECT)
        begin_data, begin_note = begin(1, 1, **look)
        parts = [samples(2 + i, 1, items[i : i + 256]) for i in range(0, len(items), 256)]
        raw = [sample for data, _ in parts for sample in decode(data).samples]
        points = smoothing.smooth(decode(begin_data), raw, aspect)
        files[name] = {
            "aspect": aspect,
            "begin": begin_note["fields"],
            "samples": [row for _, note in parts for row in note["fields"]["samples"]],
            "points": [list(point) for point in points],
        }
    return files


def document_files():
    """name -> JSON"""

    def line(seq, stroke_id, count=2, flags=0):
        items = [[START_NS + i, 0.1 * i, 0.5, 0.5, 0, 0, 0] for i in range(count)]
        return [
            begin(seq, stroke_id, flags=flags)[1],
            samples(seq + 1, stroke_id, items)[1],
            end(seq + 2, stroke_id, count, START_NS + count)[1],
        ]

    def seen(*ids):
        return {"visible": [hex(i) for i in ids]}

    def whole(*ids):
        return {"complete": [hex(i) for i in ids]}

    def from_pc(built):
        return built[1] | {"from": "pc"}

    def own(command, action_id):
        return {command: action_id if action_id is None else hex(action_id)}

    def told(*states):
        return {"states": [[hex(i), revision, undone] for i, revision, undone in states]}

    def faded(*ids):
        return {"faded": [hex(i) for i in ids]}

    phone, wipe, wipe_2 = {"side": "phone"}, 0xC1, 0xC2
    a, b, c, drag, tap = 0xA1, 0xB2, MAX_U64, 0xE1, 0xE2
    late = line(4, b, 3)

    # A normal stroke with two ghosts above it. One eraser drag takes a ghost away, a
    # tap the other two strokes.
    ghosts = [
        *line(1, a), *line(4, b, flags=GHOST_INK), *line(7, c, flags=GHOST_INK),
        erase(10, drag, [c])[1], erase(11, tap, [a, b])[1], seen(),
    ]  # fmt: skip
    after_the_ghosts = [
        own("undo", tap), seen(a), own("undo", a), seen(), own("undo", None),
        own("redo", a), own("redo", tap), seen(), own("undo", tap), seen(a),
        {"clear": [hex(a)], "action_id": hex(wipe)}, own("undo", wipe), seen(a),
    ]  # fmt: skip

    def one(seq):
        return samples(seq, a, [[START_NS + seq, 0.5, 0.5, 0.5, 0, 0, 0]])[1]

    return {
        "erase_one_of_three": [
            *line(1, a), *line(4, b), *line(7, c), seen(a, b, c), whole(a, b, c),
            erase(10, drag, [b])[1], seen(a, c), whole(a, c),
        ],
        "erase_drag_adds_up": [
            *line(1, a), *line(4, b), *line(7, c),
            erase(10, drag, [])[1], seen(a, b, c),
            erase(11, drag, [a])[1], seen(b, c),
            erase(12, drag, [c])[1], seen(b),
            erase(13, tap, [a, b])[1], seen(),
        ],
        "erase_arrives_before_its_stroke": [
            erase(1, drag, [b])[1], *line(2, a), *line(5, b), seen(a), whole(a),
        ],
        "repeated_messages_change_nothing": [
            *line(1, a), *line(1, a), *line(4, b), erase(7, drag, [a])[1], erase(7, drag, [a])[1],
            line(4, b)[1], seen(b), whole(b),
        ],
        "stroke_in_progress": [
            *line(1, a), *late[:2], seen(a, b), whole(a), late[2], seen(a, b), whole(a, b),
        ],
        "missing_samples_are_not_complete": [
            begin(1, a)[1], end(3, a, 2, START_NS)[1], seen(a), whole(),
            samples(4, a, [[START_NS, 0.5, 0.5, 0.5, 0, 0, 0]])[1], seen(a), whole(),
        ],
        "samples_after_the_end_are_refused": [
            begin(1, a)[1], one(2), end(3, a, 2, START_NS)[1], one(4), seen(a), whole(),
        ],
        "samples_with_an_old_seq_are_refused": [
            begin(1, a)[1], one(3), one(2), end(4, a, 2, START_NS)[1], seen(a), whole(),
        ],
        "samples_of_an_unknown_stroke": [
            *line(1, a)[1:], seen(), *line(4, b), hover(START_NS, 0.5, 0.5)[1],
            hover_exit(START_NS)[1], seen(b), whole(b),
        ],
        "undo_and_redo": [
            *line(1, a), *line(4, b), undo(7, b, 1)[1], seen(a), undo(8, a, 1)[1], seen(),
            redo(9, a, 2)[1], redo(10, b, 2)[1], seen(a, b), whole(a, b),
            told((a, 2, False), (b, 2, False)),
        ],
        "undo_an_eraser_drag_and_a_clear": [
            *line(1, a), *line(4, b), *line(7, c), erase(10, drag, [a])[1], erase(11, drag, [b])[1],
            clear(12, wipe, [c])[1], seen(), undo(13, wipe, 1)[1], seen(c),
            undo(14, drag, 1)[1], seen(a, b, c), redo(15, drag, 2)[1], seen(c),
        ],
        "an_old_undo_is_ignored": [
            *line(1, a), undo(4, a, 1)[1], redo(5, a, 2)[1], undo(4, a, 1)[1], seen(a),
            undo(6, a, 2)[1], seen(a), undo(7, a, 3)[1], seen(),
        ],
        "undo_arrives_before_its_stroke": [
            undo(1, b, 1)[1], *line(2, a), *line(5, b), seen(a), told((b, 1, True)),
        ],
        "clear_leaves_a_stroke_it_does_not_name": [
            *line(1, a), from_pc(clear(1, wipe, [a])), *line(4, b), seen(b), whole(b),
        ],
        "a_tie_on_the_phone_goes_to_the_pc": [
            phone, *line(1, a), *line(4, b), undo(7, a, 1)[1], redo(8, a, 2)[1], undo(9, b, 1)[1],
            from_pc(action_states([[a, 2, True], [b, 1, False]])), seen(b),
            told((a, 2, True), (b, 1, False)),
        ],
        "a_tie_on_the_pc_goes_to_the_pc": [
            *line(1, a), *line(4, b), from_pc(undo(1, a, 1)), from_pc(redo(2, a, 2)),
            action_states([[a, 2, True], [b, 1, True]])[1], seen(a),
            told((a, 2, False), (b, 1, True)),
        ],
        "undo_on_the_phone_takes_back_its_own_actions": [
            phone, own("undo", None), *line(1, a), *line(4, b), *line(7, c),
            from_pc(clear(1, wipe, [b])), seen(a, c), erase(10, drag, [a])[1], seen(c),
            own("undo", drag), seen(a, c), own("undo", c), seen(a),
            own("undo", a), seen(), own("undo", None),
            own("redo", a), own("redo", c), own("redo", drag), own("redo", None), seen(c),
        ],
        "undo_on_the_pc_takes_back_the_last_action": [
            *line(1, a), *line(4, b), *line(7, c), {"clear": [hex(a), hex(b), hex(c)],
            "action_id": hex(wipe)}, seen(), own("undo", wipe), seen(a, b, c), own("undo", c),
            seen(a, b), own("redo", c), own("redo", wipe), seen(), own("undo", wipe),
            erase(10, drag, [b])[1], own("redo", None), own("undo", drag), seen(a, b, c),
        ],
        "a_new_stroke_empties_the_redo_list": [
            phone, *line(1, a), own("undo", a), *line(5, b), own("redo", None), seen(b),
            own("undo", b), from_pc(clear(1, wipe, [])), own("redo", None), seen(),
        ],
        "a_stroke_in_progress_is_not_undone_or_cleared": [
            phone, *line(1, a), *late[:2], own("undo", a), seen(b), own("undo", None),
            {"clear": [], "action_id": hex(wipe)}, seen(b), late[2],
            {"clear": [hex(b)], "action_id": hex(wipe_2)}, seen(), own("undo", wipe_2), seen(b),
        ],
        "an_undo_without_effect_is_skipped": [
            *line(1, a), erase(4, tap, [])[1], *line(5, b), erase(8, drag, [b])[1],
            from_pc(clear(1, wipe, [a, b])), undo(9, wipe, 1)[1], undo(10, a, 1)[1],
            own("undo", drag), own("undo", b), own("undo", None), seen(),
        ],
        "faded_ghost_ink_is_skipped_by_undo": [*ghosts, faded(b, c), seen(), *after_the_ghosts],
        "faded_ghost_ink_is_skipped_by_undo_on_the_phone": [
            phone, *ghosts, faded(b, c), seen(), *after_the_ghosts,
        ],
        "faded_ghost_ink_is_skipped_by_redo": [
            *ghosts, own("undo", tap), own("undo", drag), seen(a, b, c), own("undo", c),
            seen(a, b), own("undo", b), seen(a), own("redo", b), seen(a, b), faded(b, c),
            seen(a), own("redo", tap), seen(), own("redo", None), own("undo", tap), seen(a),
            undo(12, b, 3)[1], redo(13, b, 4)[1], seen(a),
        ],
    }  # fmt: skip


def recording_files():
    """name -> (bytes, JSON). `probes` are [x, y, "ink" or "clear"], by hand."""
    files = {}

    def add(name, recording, visible, probes, **more):
        note = {
            "height": 720,
            "background": "#111111",
            "records": recording.count,
            "visible": [hex(i) for i in visible],
            "probes": probes,
        } | more
        files[name] = (recording.data, note)

    # Along one line the pressure goes from nothing to full: half a width off
    # the middle there is ink at the thick end and none at the thin end.
    ramp = Recording()
    ramp.stroke(
        1,
        movement(straight(0.1, 0.5, 0.9, 0.5), 1.0, pressure=lambda u: u),
        width=LARGE,
    )
    ramp_probes = [
        [0.5, 0.5, "ink"], [0.12, 0.5, "ink"], [0.88, 0.5, "ink"],
        [0.85, 0.4965, "ink"], [0.85, 0.5035, "ink"], [0.15, 0.4965, "clear"],
        [0.15, 0.5035, "clear"], [0.92, 0.5, "clear"], [0.08, 0.5, "clear"], [0.5, 0.52, "clear"],
    ]  # fmt: skip
    add("pressure_ramp", ramp, [1], ramp_probes)

    # Fast loops in three looks. The see-through one crosses itself.
    curves = Recording()
    t = curves.stroke(1, movement(loops(0.15, 0.3, 0.12, 2.0, 0.0), 0.7), colour=WHITE)
    t = curves.stroke(
        2,
        movement(loops(0.4, 0.3, 0.08, 3.0, 0.3), 0.9, start_ns=t + 10**8),
        colour=ORANGE,
        width=LARGE,
    )
    curves.stroke(
        3,
        movement(loops(0.2, 0.75, 0.1, 4.0, 0.5), 1.5, start_ns=t + 10**8),
        colour=BLUE_SEE_THROUGH,
        width=LARGE,
    )
    right, down = 0.15 + 0.12 / ASPECT, 0.3 + 0.12
    add(
        "fast_curves",
        curves,
        [1, 2, 3],
        [
            [right, 0.3, "ink"],
            [0.15, down, "ink"],
            [0.15, 0.3, "clear"],
            [0.9, 0.3, "clear"],
        ],
        probe_radius=3,
    )

    # A tap, and a pen that stays still while it presses harder.
    dots = Recording()
    t = dots.stroke(
        1,
        [
            [START_NS, 0.25, 0.5, 0.5, 0, 0, 1],
            [START_NS + STEP_NS, 0.25, 0.5, 0, 0, 0, 2],
        ],
        width=LARGE,
    )
    press = [[t + 10**8 + i * STEP_NS, 0.75, 0.5, i / 48, 0, 0, 0] for i in range(49)]
    dots.stroke(2, press, width=LARGE)
    add(
        "dots",
        dots,
        [1, 2],
        [[0.25, 0.5, "ink"], [0.75, 0.5, "ink"], [0.752, 0.5, "ink"], [0.75, 0.4965, "ink"],
         [0.755, 0.5, "clear"], [0.5, 0.5, "clear"]],
    )  # fmt: skip

    # Leaves on the right, moves down outside, comes back lower: nothing may be
    # drawn along the edge in between.
    leaves = Recording()
    corners = [(0.7, 0.3), (1.2, 0.3), (1.2, 0.7), (0.7, 0.7)]
    path = []
    for (x0, y0), (x1, y1) in pairwise(corners):
        start = path[-1][0] + STEP_NS if path else START_NS
        path += movement(straight(x0, y0, x1, y1), 0.4, start_ns=start)
    for i, item in enumerate(path):
        item[-1] = (1 if i == 0 else 0) | (2 if i == len(path) - 1 else 0)
    leaves.stroke(1, path)
    add(
        "leaves_the_target",
        leaves,
        [1],
        [[0.9, 0.3, "ink"], [0.995, 0.3, "ink"], [0.9, 0.7, "ink"], [0.995, 0.7, "ink"],
         [0.997, 0.5, "clear"], [0.997, 0.4, "clear"], [0.997, 0.6, "clear"], [0.85, 0.5, "clear"]],
    )  # fmt: skip

    # Hover, three lines, then the middle one is erased.
    erased = Recording()
    t = START_NS
    for i in range(30):
        t = START_NS + i * 2 * STEP_NS
        erased.add(t, hover(t, 0.1 + i / 300, 0.2 + i / 300))
    erased.add(t, hover_exit(t))
    for stroke_id, y in ((0x51, 0.3), (0x52, 0.5), (0x53, 0.7)):
        t = erased.stroke(stroke_id, movement(straight(0.2, y, 0.8, y), 0.3, start_ns=t + 10**8))
    for i in range(30):
        t += 2 * STEP_NS
        erased.add(t, hover(t, 0.5, 0.45 + i / 300, flags=1))
        if i in (0, 15):
            erased.add(t, erase(erased.next_seq(), 0xE1, [] if i == 0 else [0x52]))
    erased.add(t + STEP_NS, hover_exit(t + STEP_NS))
    add(
        "hover_and_erase",
        erased,
        [0x51, 0x53],
        [[0.5, 0.3, "ink"], [0.5, 0.7, "ink"], [0.5, 0.5, "clear"], [0.3, 0.5, "clear"],
         [0.7, 0.5, "clear"], [0.15, 0.25, "clear"]],
    )  # fmt: skip

    # The ramp, cut off a little after the middle, inside a record.
    half = START_NS + 125 * STEP_NS
    cut = Recording()
    whole = movement(straight(0.1, 0.5, 0.9, 0.5), 1.0, pressure=lambda u: u)
    cut.add(START_NS, begin(cut.next_seq(), 1, width=LARGE))
    for i in range(0, len(whole), 2):
        if whole[i][0] > half:
            break
        cut.add(whole[i + 1][0], samples(cut.next_seq(), 1, whole[i : i + 2]))
    cut.data = cut.data[:-20]
    cut.count -= 1
    add(
        "cut_off",
        cut,
        [1],
        [
            [0.3, 0.5, "ink"],
            [0.48, 0.5, "ink"],
            [0.55, 0.5, "clear"],
            [0.85, 0.5, "clear"],
        ],
        problem="cut off",
    )

    # Damage in the middle: what came before is kept, what comes after is not
    # looked at. An unknown type is no damage. The first target is 21:9, the other 4:3.
    bad_hover = hover(START_NS, 0, 0)[0][:9] + struct.pack("<ffB", math.nan, 0, 0)
    for name, aspect, damage in (
        ("damaged_message", 21 / 9, bad_hover),
        ("damaged_length", 4 / 3, b""),
    ):
        damaged = Recording(aspect=aspect)
        t = damaged.stroke(1, movement(straight(0.2, 0.3, 0.8, 0.3), 0.3), width=LARGE)
        damaged.add(t, (bytes([0xEE, 1, 2, 3]), None))
        t = damaged.stroke(2, movement(straight(0.5, 0.4, 0.5, 0.8), 0.3, start_ns=t + 1))
        count = damaged.count
        damaged.add(t, (damage, None))
        damaged.stroke(3, movement(straight(0.2, 0.9, 0.8, 0.9), 0.3, start_ns=t + 1))
        damaged.count = count
        add(
            name,
            damaged,
            [1, 2],
            [[0.5, 0.3, "ink"], [0.5, 0.6, "ink"], [0.3, 0.6, "clear"], [0.5, 0.9, "clear"]],
            problem="damaged",
        )

    files["bad_aspect"] = (
        b"INKL" + struct.pack("<HHfqq", 1, 0, math.nan, 0, 0),
        {"error": "no valid screen shape"},
    )
    files["bad_magic"] = (
        b"INKX" + ramp.data[4:],
        {"error": "not an Inkline recording"},
    )
    files["bad_short_header"] = (ramp.data[:20], {"error": "cut off"})
    files["bad_newer_version"] = (Recording(version=2).data, {"error": "newer version"})
    return files


# --- Writing and comparing ----------------------------------------------------


def as_json(value) -> bytes:
    return (_format(value) + "\n").encode()


def _format(value, indent: str = "") -> str:
    """Readable JSON: one line for each key, and for each row of a table."""
    inner = indent + " "
    if isinstance(value, dict) and value:
        rows = [f"{inner}{json.dumps(key)}: {_format(item, inner)}" for key, item in value.items()]
        return "{\n" + ",\n".join(rows) + f"\n{indent}}}"
    if isinstance(value, list) and value and isinstance(value[0], list | dict):
        return "[\n" + ",\n".join(inner + json.dumps(row) for row in value) + f"\n{indent}]"
    return json.dumps(value)


# The line's default numbers, for pc/config.toml and Config.kt alike.
DEFAULTS = {
    "max_widths": [SMALL, MEDIUM, LARGE],
    "min_width_ratio": 0.25,
    "pressure_curve": 0.7,
    "min_cutoff_hz": 3.0,
    "beta": 30.0,
    "d_cutoff_hz": 10.0,
}


def build() -> dict[str, bytes]:
    """Every golden file except the pictures: path below `fixtures/` -> bytes."""
    files = {"defaults.json": as_json(DEFAULTS), "pairing.json": as_json(pairing_example())}
    for name, (data, note) in message_files().items():
        files[f"messages/{name}.bin"] = data
        files[f"messages/{name}.json"] = as_json(note)
    for name, note in smoothing_files().items():
        files[f"smoothing/{name}.json"] = as_json(note)
    for name, steps in document_files().items():
        files[f"document/{name}.json"] = as_json(steps)
    for name, (data, note) in recording_files().items():
        files[f"ink/{name}.ink"] = data
        files[f"ink/{name}.json"] = as_json(note)
    return files


def main() -> int:
    parser = argparse.ArgumentParser(description="Write the golden files in fixtures/.")
    parser.add_argument("--check", action="store_true", help="compare instead of writing")
    options = parser.parse_args()

    files = build()
    pictures = {
        name[:-4] + ".png" for name in files if name.endswith(".ink") and "/bad_" not in name
    }
    there = {
        path.relative_to(FIXTURES).as_posix() for path in FIXTURES.rglob("*") if path.is_file()
    }
    if options.check:
        problems = [f"missing: {name}" for name in sorted((files.keys() | pictures) - there)]
        problems += [
            f"not made by make_fixtures.py: {name}"
            for name in sorted(there - files.keys() - pictures)
        ]
        problems += [
            f"different: {name}"
            for name in sorted(files.keys() & there)
            if (FIXTURES / name).read_bytes() != files[name]
        ]
        print(
            "\n".join(problems)
            or f"{len(files)} golden files match, {len(pictures)} pictures are there"
        )
        return 1 if problems else 0

    from inkline import replay

    for name, data in files.items():
        path = FIXTURES / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    for picture in sorted(pictures):
        recording = FIXTURES / (picture[:-4] + ".ink")
        note = json.loads(files[picture[:-4] + ".json"])
        replay.main(
            [
                *(str(recording), "--png", str(FIXTURES / picture)),
                *("--height", str(note["height"]), "--background", note["background"]),
            ]
        )
    print(f"{len(files)} golden files and {len(pictures)} pictures written")
    for name in sorted(there - files.keys() - pictures):
        print(f"not made by this script, delete it if it is old: {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
