"""Pairing a phone: who may, how often, and what the code is (PROTOCOL.md 11).

No network and no window here, and the time comes from outside, so that every
wrong turn can be tested.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from enum import Enum, auto

from inkline import config
from inkline.identity import short_name
from inkline.protocol import PairNonce, PairReveal, PairStart, Reason

TOKEN_BYTES = 32
NONCE_BYTES = 16


class Refusal(Exception):
    """The attempt is over. `reason` goes to the phone."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason.name)
        self.reason = reason


def commitment(phone_id: str, nonce_a: str) -> str:
    return hashlib.sha256(f"inkline-commit-v1:{nonce_a}:{phone_id}".encode()).hexdigest()


def code_of(phone_id: str, cert_fp: str, nonce_a: str, nonce_b: str) -> str:
    text = f"inkline-pair-v1:{phone_id}:{cert_fp}:{nonce_a}:{nonce_b}"
    digest = hashlib.sha256(text.encode()).digest()
    return f"{int.from_bytes(digest[:4]) % 1_000_000:06d}"


class Step(Enum):
    STARTED = auto()
    CODE_SHOWN = auto()
    MATCHED = auto()


class Attempt:
    def __init__(self, start: PairStart, nonce_b: str, until: float) -> None:
        self.phone_id = start.phone_id
        self.name = short_name(start.name) or "Phone"
        self.commit = start.commit
        self.nonce_b = nonce_b
        self.until = until
        self.step = Step.STARTED
        self.code = ""


class Pairing:
    """One attempt at a time, and a few codes in each window."""

    def __init__(
        self,
        settings: config.Pairing,
        cert_fp: str,
        now: Callable[[], float] = time.monotonic,
        random_hex: Callable[[int], str] = secrets.token_hex,
    ) -> None:
        self._settings = settings
        self._cert_fp = cert_fp
        self._now = now
        self._random_hex = random_hex
        self._until = 0.0
        self._codes_left = 0
        self.attempt: Attempt | None = None

    def open(self) -> None:
        """The user asked for it. A new window with new codes."""
        self._until = self._now() + self._settings.open_s
        self._codes_left = self._settings.codes

    def close(self) -> None:
        self._until = 0.0

    @property
    def seconds_left(self) -> float:
        """0 when a phone can't start pairing any more."""
        return max(self._until - self._now(), 0.0) if self._codes_left else 0.0

    @property
    def out_of_codes(self) -> bool:
        return self._now() < self._until and not self._codes_left

    def start(self, message: PairStart) -> tuple[Attempt, PairNonce]:
        if self._now() >= self._until:
            raise Refusal(Reason.PAIRING_CLOSED)
        if not self._codes_left:
            raise Refusal(Reason.TOO_MANY_CODES)
        if self.attempt is not None:
            raise Refusal(Reason.PAIRING_BUSY)
        until = min(self._until, self._now() + self._settings.reveal_s)
        self.attempt = Attempt(message, self._random_hex(NONCE_BYTES), until)
        return self.attempt, PairNonce(self.attempt.nonce_b)

    def reveal(self, attempt: Attempt, message: PairReveal) -> None:
        """The attempt has its code after this."""
        self._expect(attempt, Step.STARTED)
        if not hmac.compare_digest(attempt.commit, commitment(attempt.phone_id, message.nonce)):
            raise Refusal(Reason.PAIRING_FAILED)
        self._codes_left -= 1
        attempt.code = code_of(attempt.phone_id, self._cert_fp, message.nonce, attempt.nonce_b)
        attempt.step = Step.CODE_SHOWN
        attempt.until = self._until

    def confirm(self, attempt: Attempt) -> None:
        self._expect(attempt, Step.CODE_SHOWN)
        attempt.step = Step.MATCHED

    def allow(self, attempt: Attempt) -> str:
        """A new token for the phone. Pairing closes, because it has done its work."""
        self._expect(attempt, Step.MATCHED)
        self.over(attempt)
        self.close()
        return self._random_hex(TOKEN_BYTES)

    def over(self, attempt: Attempt) -> None:
        """The connection of this attempt has ended, for whatever reason."""
        if self.attempt is attempt:
            self.attempt = None

    def seconds_to_answer(self, attempt: Attempt) -> float:
        return max(attempt.until - self._now(), 0.0)

    def late(self) -> Reason:
        """Why an attempt that ran out of time is over."""
        return Reason.PAIRING_CLOSED if self._now() >= self._until else Reason.PAIRING_FAILED

    def _expect(self, attempt: Attempt, step: Step) -> None:
        if self._now() >= attempt.until:
            raise Refusal(self.late())
        if self.attempt is not attempt or attempt.step is not step:
            raise Refusal(Reason.PAIRING_FAILED)
