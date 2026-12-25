"""Terminal apps glowup knows how to style.

To support another terminal (for example GNOME Terminal on Linux), add a
module with a class that follows ``base.Terminal`` and list it here.
"""
from __future__ import annotations

from typing import List

from .base import Terminal
from .ghostty import Ghostty
from .iterm2 import ITerm2
from .terminal_app import TerminalApp

ALL: List[Terminal] = [TerminalApp(), ITerm2(), Ghostty()]

__all__ = ["ALL", "Terminal", "TerminalApp"]
