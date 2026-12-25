from __future__ import annotations

from pathlib import Path
from typing import Callable, List

from ..engine import Change
from ..env import Env
from ..themes import Theme

from ..targets import FONT_FAMILY, FONT_SIZE  # noqa: E402,F401

FONT_POSTSCRIPT = "JetBrainsMonoNF-Regular"


class Terminal:
    """One terminal app. Subclasses only describe changes; they never make them."""

    label = ""

    def detect(self, env: Env) -> bool:
        """Is this terminal present for this user?"""
        raise NotImplementedError

    def skip_reason(self, env: Env) -> str:
        """A sentence for the user when this terminal is deliberately left alone, else ''."""
        return ""

    def plan(self, env: Env, theme: Theme, exists: Callable[[Path], bool]) -> List[Change]:
        """The changes needed to give this terminal the theme and font.

        ``exists`` says whether a path is taken. glowup never replaces a file,
        so a terminal picks a free name with ``free_name`` when it adds one.
        """
        raise NotImplementedError

    def next_step(self, theme: Theme) -> str:
        """One sentence telling the user how to see the result."""
        return ""


def free_name(directory: Path, stem: str, suffix: str, exists: Callable[[Path], bool]) -> Path:
    """``stem + suffix`` in ``directory``, or ``stem-2``, ``stem-3``... if that is taken."""
    candidate = directory / f"{stem}{suffix}"
    number = 2
    while exists(candidate):
        candidate = directory / f"{stem}-{number}{suffix}"
        number += 1
    return candidate
