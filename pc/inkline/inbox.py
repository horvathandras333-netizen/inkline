"""Hands calls from other threads to one thread, in order."""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable

# So many calls in one go. A phone that sends a long drawing again must not hold
# up the window.
AT_ONCE = 200
log = logging.getLogger(__name__)


class Inbox:
    """`wake` is called from any thread. It must make the owner's thread call `run` soon."""

    def __init__(self, wake: Callable[[], None]) -> None:
        self._wake = wake
        self._calls: deque[tuple[Callable, tuple]] = deque()
        self._lock = threading.Lock()
        self._woken = False

    def put(self, call: Callable, *arguments: object) -> None:
        with self._lock:
            self._calls.append((call, arguments))
            woken, self._woken = self._woken, True
        if not woken:
            self._wake()

    def run(self) -> None:
        for _ in range(AT_ONCE):
            with self._lock:
                if not self._calls:
                    self._woken = False
                    return
                call, arguments = self._calls.popleft()
            try:
                call(*arguments)
            except Exception:
                # Nobody would call `run` again, and no later message would get through.
                log.exception("a call from another thread failed")
        self._wake()
