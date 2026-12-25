"""The exact bytes of every file glowup can create outside its own folder.

Undo and repair use this to answer one question without trusting any
record on disk: "is this file, byte for byte, something glowup writes?"
Only then may it be deleted.
"""
from __future__ import annotations

from typing import Dict

from .fsutil import sha256
from .planner import load_assets
from .targets import FONT_FILES
from .terminals import ghostty, iterm2
from .themes import THEMES


def expected_files() -> Dict[str, bytes]:
    """Checksum -> contents, for the fonts, Ghostty theme files and iTerm2 profiles."""
    assets = load_assets()
    table = {}
    for name in FONT_FILES:
        data = assets[f"fonts/{name}"]
        table[sha256(data)] = data
    for theme in THEMES.values():
        for data in (ghostty.build_theme_file(theme).encode("utf-8"), iterm2.ITerm2().render(theme)):
            table[sha256(data)] = data
    return table
