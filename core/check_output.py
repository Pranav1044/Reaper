"""Quiet automated-check output: failures and one summary line."""

from __future__ import annotations

import sys
from contextlib import contextmanager
from typing import Iterator


class _QuietStream:
    def __init__(self) -> None:
        self._buf = ""
        self._keep_details = False

    def write(self, text: str) -> int:
        self._buf += text
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            self._emit(line)
        return len(text)

    def _emit(self, line: str) -> None:
        stripped = line.strip()
        if not stripped:
            return
        if stripped.startswith("PASS: every") or stripped.startswith("FAIL:"):
            self._keep_details = False
            sys.__stdout__.write(line + "\n")
            return
        if "FAIL" in stripped:
            self._keep_details = True
            sys.__stdout__.write(line + "\n")
            return
        if self._keep_details and line.startswith("    "):
            sys.__stdout__.write(line + "\n")
            return
        self._keep_details = False

    def flush(self) -> None:
        if self._buf:
            self._emit(self._buf)
            self._buf = ""
        sys.__stdout__.flush()


@contextmanager
def quiet_checks(verbose: bool = False) -> Iterator[None]:
    if verbose:
        yield
        return
    previous = sys.stdout
    sys.stdout = _QuietStream()  # type: ignore[assignment]
    try:
        yield
    finally:
        sys.stdout.flush()
        sys.stdout = previous
