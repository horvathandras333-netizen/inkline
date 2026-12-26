"""Reads the golden files in `fixtures/`, whose format is in PROTOCOL.md 8."""

import json
from pathlib import Path

from inkline import protocol
from inkline.protocol import ActionState, Colour, Message, Sample

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def files(folder: str, pattern: str = "*.json") -> list[Path]:
    """Fails if there are none, so that a moved folder can't pass as no work."""
    found = sorted((FIXTURES / folder).glob(pattern))
    assert found, f"no {pattern} in {FIXTURES / folder}"
    return found


def name(path: Path) -> str:
    """`verify.py` looks for these names in the results, to see that no file was left out."""
    return f"{path.parent.name}/{path.stem}"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sample(row: list) -> Sample:
    return Sample(int(row[0]), *row[1:])


def message(note: dict) -> Message:
    """Every message is built from its fields, whose names are those of PROTOCOL.md."""
    kind = KINDS[note["message"]]
    return kind(**{name: _value(name, value) for name, value in note["fields"].items()})


KINDS = {
    "STROKE_BEGIN": protocol.StrokeBegin,
    "SAMPLES": protocol.Samples,
    "STROKE_END": protocol.StrokeEnd,
    "HOVER": protocol.Hover,
    "HOVER_EXIT": protocol.HoverExit,
    "ERASE": protocol.Erase,
    "UNDO": protocol.Undo,
    "REDO": protocol.Redo,
    "CLEAR": protocol.Clear,
    "ACTION_STATES": protocol.ActionStates,
    "TOOL_STATE": protocol.ToolState,
    "GHOST": protocol.Ghost,
    "MODE": protocol.SetMode,
    "OVERLAY": protocol.ShowOverlay,
    "SAVE_PNG": protocol.SavePng,
    "HUD": protocol.Hud,
    "TARGET": protocol.Target,
    "STATE": protocol.State,
    "HELLO": protocol.Hello,
    "WELCOME": protocol.Welcome,
    "REFUSED": protocol.Refused,
    "ACK": protocol.Ack,
    "PING": protocol.Ping,
    "PONG": protocol.Pong,
    "STATS": protocol.Stats,
    "PAIR_START": protocol.PairStart,
    "PAIR_NONCE": protocol.PairNonce,
    "PAIR_REVEAL": protocol.PairReveal,
    "PAIR_CONFIRM": protocol.PairConfirm,
    "PAIR_RESULT": protocol.PairResult,
}


def ident(text: str) -> int:
    return int(text, 16)


def _value(name: str, value):
    match name:
        case "stroke_id" | "action_id" | "drawing_id":
            return ident(value)
        case "t_ns" | "sent_ns" | "received_ns" | "answered_ns":
            return int(value)
        case "stroke_ids":
            return tuple(map(ident, value))
        case "states":
            return tuple(ActionState(ident(i), *rest) for i, *rest in value)
        case "samples":
            return tuple(map(sample, value))
        case "colour":
            return Colour(*value)
    return value
