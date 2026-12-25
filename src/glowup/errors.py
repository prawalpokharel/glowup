"""Errors that are shown to the user as plain English, never as a traceback."""
from __future__ import annotations


class GlowupError(Exception):
    """Something went wrong in a way we can explain.

    ``message`` says what happened. ``hint`` says what to do next.
    """

    def __init__(self, message: str, hint: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
