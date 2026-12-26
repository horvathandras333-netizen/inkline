"""The drawing: strokes, and what was done to them.

PROTOCOL.md section 5 is the definition. The phone's twin is `ink/Document.kt`,
and both run the scenarios in `fixtures/document/`.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import batched

from inkline.protocol import (
    MAX_ERASED,
    MAX_STATES,
    ActionState,
    ActionStates,
    Clear,
    Erase,
    Message,
    Redo,
    Sample,
    Samples,
    StrokeBegin,
    StrokeEnd,
    Undo,
)


@dataclass(slots=True)
class Stroke:
    begin: StrokeBegin
    last_seq: int
    samples: list[Sample] = field(default_factory=list)
    end: StrokeEnd | None = None

    @property
    def complete(self) -> bool:
        """Ended, with every sample there."""
        return self.end is not None and self.end.sample_count == len(self.samples)


class Document:
    """`on_pc` says whose copy this is: it decides ties, and what undo takes back."""

    def __init__(self, on_pc: bool = True) -> None:
        self.on_pc = on_pc
        self.strokes: dict[int, Stroke] = {}
        """In drawing order: a later stroke lies on top."""
        self._covers: dict[int, set[int]] = {}
        """The strokes that each erase or clear removes."""
        self._clears_from_pc: list[int] = []
        self._states: dict[int, tuple[int, bool]] = {}
        """Revision and "undone" of each action that was ever undone."""
        self._undoable: list[int] = []
        self._redoable: list[int] = []
        self.left: dict[int, float] = {}
        """How much of a ghost stroke can still be seen, from 1 to 0 (`ghosts.py`).
        A stroke that isn't in here is whole. At 0 it is gone, whatever undo does."""

    def apply(self, message: Message, from_pc: bool = False) -> bool:
        """Take in one message. False if it changed nothing.

        A repeated message changes nothing, and an action may arrive before the
        stroke it names.
        """
        match message:
            case StrokeBegin():
                if message.stroke_id in self.strokes:
                    return False
                self.strokes[message.stroke_id] = Stroke(message, message.seq)
                self._new_action(message.stroke_id, from_pc)
                return True
            case Samples() | StrokeEnd():
                stroke = self.strokes.get(message.stroke_id)
                if stroke is None or stroke.end is not None or message.seq <= stroke.last_seq:
                    return False
                stroke.last_seq = message.seq
                if isinstance(message, StrokeEnd):
                    stroke.end = message
                else:
                    stroke.samples.extend(message.samples)
                return True
            case Erase() | Clear():
                return self._cover(message, from_pc)
            case Undo() | Redo():
                undone = isinstance(message, Undo)
                return self._set_state(message.action_id, message.revision, undone, from_pc)
            case ActionStates():
                return any([self._set_state(*state, from_pc) for state in message.states])
        return False

    def empty(self) -> None:
        """Forget everything. The other side sends its drawing again."""
        self.__init__(self.on_pc)

    def visible(self) -> list[Stroke]:
        """The strokes to draw, bottom first."""
        covered = self._covered()
        return [
            s
            for i, s in self.strokes.items()
            if self._active(i) and not covered[i] and not self._faded(i)
        ]

    # --- what the user does on this side. `seq` gives the next number of this direction.

    def can_undo(self) -> bool:
        return self._last_undoable() is not None

    def can_redo(self) -> bool:
        return self._last_redoable() is not None

    def undo(self, seq: Callable[[], int]) -> Undo | None:
        """Takes back the last action. The message is for the other side."""
        action_id = self._last_undoable()
        if action_id is None:
            return None
        message = Undo(seq(), action_id, self._revision(action_id) + 1)
        self.apply(message, self.on_pc)
        self._redoable.append(action_id)
        return message

    def redo(self, seq: Callable[[], int]) -> Redo | None:
        action_id = self._last_redoable()
        if action_id is None:
            return None
        self._redoable.pop()
        message = Redo(seq(), action_id, self._revision(action_id) + 1)
        self.apply(message, self.on_pc)
        return message

    def clear(self, action_id: int, seq: Callable[[], int]) -> list[Clear]:
        """Removes every finished stroke that can be seen. Nothing if there is none."""
        ids = [s.begin.stroke_id for s in self.visible() if s.end is not None]
        messages = [Clear(seq(), action_id, part) for part in batched(ids, MAX_ERASED)]
        for message in messages:
            self.apply(message, self.on_pc)
        return messages

    def told_again(self) -> list[Clear | ActionStates]:
        """After a reconnect: what the other side may have missed (PROTOCOL.md 10.3)."""
        clears = [
            Clear(0, action_id, part)
            for action_id in self._clears_from_pc
            for part in batched(sorted(self._covers[action_id]), MAX_ERASED)
        ]
        states = [ActionState(i, *state) for i, state in self._states.items()]
        return [*clears, *(ActionStates(part) for part in batched(states, MAX_STATES))]

    # ---

    def _new_action(self, action_id: int, from_pc: bool) -> None:
        self._redoable.clear()
        if self.on_pc or not from_pc:
            self._undoable.append(action_id)

    def _cover(self, message: Erase | Clear, from_pc: bool) -> bool:
        covered = self._covers.get(message.action_id)
        if covered is None:
            covered = self._covers[message.action_id] = set()
            self._new_action(message.action_id, from_pc)
            if from_pc and isinstance(message, Clear):
                self._clears_from_pc.append(message.action_id)
        before = len(covered)
        covered.update(message.stroke_ids)
        return len(covered) > before

    def _set_state(self, action_id: int, revision: int, undone: bool, from_pc: bool) -> bool:
        known = self._states.get(action_id, (0, False))
        if (revision, undone) == known or (revision, from_pc) <= (known[0], False):
            return False
        self._states[action_id] = (revision, undone)
        return True

    def _active(self, action_id: int) -> bool:
        return not self._states.get(action_id, (0, False))[1]

    def _faded(self, stroke_id: int) -> bool:
        return self.left.get(stroke_id) == 0.0

    def _revision(self, action_id: int) -> int:
        return self._states.get(action_id, (0, False))[0]

    def _covered(self) -> Counter[int]:
        """How many active erases and clears name each stroke."""
        counts: Counter[int] = Counter()
        for action_id, stroke_ids in self._covers.items():
            if self._active(action_id):
                counts.update(stroke_ids)
        return counts

    def _last_undoable(self) -> int | None:
        """The last action whose undo would change what can be seen."""
        covered = self._covered()

        def shows(stroke_id: int, by_others: int) -> bool:
            known = stroke_id in self.strokes and self._active(stroke_id)
            return known and covered[stroke_id] == by_others and not self._faded(stroke_id)

        for action_id in reversed(self._undoable):
            if not self._active(action_id):
                continue
            if action_id in self._covers:
                if any(shows(stroke_id, 1) for stroke_id in self._covers[action_id]):
                    return action_id
            elif self.strokes[action_id].end is not None and shows(action_id, 0):
                return action_id
        return None

    def _last_redoable(self) -> int | None:
        while self._redoable:
            action_id = self._redoable[-1]
            # Something else has brought it back, or its strokes have faded since.
            about = self._covers.get(action_id, {action_id})
            if not self._active(action_id) and not all(map(self._faded, about)):
                return action_id
            self._redoable.pop()
        return None
