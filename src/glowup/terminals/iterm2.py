"""iTerm2, through its Dynamic Profiles folder.

A dynamic profile is one JSON file that iTerm2 picks up on its own. Adding
and removing that file is all glowup does: iTerm2's own settings are never
edited, which keeps undo trivial.
"""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List

from ..engine import Change, WriteFile
from ..env import Env
from ..targets import iterm_profiles_dir
from ..themes import Theme, rgb
from .base import FONT_POSTSCRIPT, FONT_SIZE, Terminal, free_name

_NAMESPACE = uuid.UUID("6f1c2a4e-5b7d-4c8e-9a10-676c6f777570")


def _colour(hex_colour: str) -> Dict[str, Any]:
    r, g, b = rgb(hex_colour)
    return {
        "Red Component": round(r / 255, 6),
        "Green Component": round(g / 255, 6),
        "Blue Component": round(b / 255, 6),
        "Alpha Component": 1,
        "Color Space": "sRGB",
    }


def build_profile(theme: Theme) -> Dict[str, Any]:
    profile: Dict[str, Any] = {
        "Name": theme.profile_name,
        "Guid": str(uuid.uuid5(_NAMESPACE, theme.key)).upper(),
        "Normal Font": f"{FONT_POSTSCRIPT} {FONT_SIZE}",
        "Non Ascii Font": f"{FONT_POSTSCRIPT} {FONT_SIZE}",
        "Use Non-ASCII Font": False,
        "Background Color": _colour(theme.background),
        "Foreground Color": _colour(theme.foreground),
        "Bold Color": _colour(theme.foreground),
        "Cursor Color": _colour(theme.cursor),
        "Cursor Text Color": _colour(theme.background),
        "Selection Color": _colour(theme.selection),
        "Selected Text Color": _colour(theme.foreground),
        "Link Color": _colour(theme.ansi[4]),
        "Columns": 100,
        "Rows": 28,
    }
    for index, colour in enumerate(theme.ansi):
        profile[f"Ansi {index} Color"] = _colour(colour)
    return profile


class ITerm2(Terminal):
    label = "iTerm2"

    def _support_dir(self, env: Env):
        return env.home / "Library" / "Application Support" / "iTerm2"

    def detect(self, env: Env) -> bool:
        if env.platform != "darwin":
            return False
        return env.app_installed("iTerm.app") or self._support_dir(env).is_dir()

    def profiles_dir(self, env: Env) -> Path:
        return iterm_profiles_dir(env)

    def render(self, theme: Theme) -> bytes:
        return (json.dumps({"Profiles": [build_profile(theme)]}, indent=2) + "\n").encode("utf-8")

    def plan(self, env: Env, theme: Theme, exists: Callable[[Path], bool]) -> List[Change]:
        return [
            WriteFile(
                # A file of yours that happens to be called glowup.json is left alone.
                path=free_name(self.profiles_dir(env), "glowup", ".json", exists),
                data=self.render(theme),
                group="iTerm2",
                summary=f'add a profile called "{theme.profile_name}" (your current profile is left as it is)',
            )
        ]

    def next_step(self, theme: Theme) -> str:
        return (
            f'iTerm2: choose Profiles > "{theme.profile_name}" from the menu bar. '
            "To keep it, open Settings > Profiles > Other Actions > Set as Default."
        )
