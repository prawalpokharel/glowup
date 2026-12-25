"""Apple's Terminal.app.

Terminal keeps its profiles in the ``com.apple.Terminal`` preferences under
"Window Settings". Colours and fonts are stored there as small keyed
archives (the format NSKeyedArchiver writes), which we build by hand so that
no Objective-C bridge is needed.
"""
from __future__ import annotations

import plistlib
from pathlib import Path
from typing import Optional, Any, Callable, Dict, List

from ..engine import Change, SetPrefs
from ..env import Env
from ..targets import TERMINAL_DOMAIN, terminal_plist
from ..themes import Theme, rgb
from .base import FONT_POSTSCRIPT, FONT_SIZE, Terminal

DOMAIN = TERMINAL_DOMAIN

_ANSI_KEYS = [
    "ANSIBlackColor", "ANSIRedColor", "ANSIGreenColor", "ANSIYellowColor",
    "ANSIBlueColor", "ANSIMagentaColor", "ANSICyanColor", "ANSIWhiteColor",
    "ANSIBrightBlackColor", "ANSIBrightRedColor", "ANSIBrightGreenColor",
    "ANSIBrightYellowColor", "ANSIBrightBlueColor", "ANSIBrightMagentaColor",
    "ANSIBrightCyanColor", "ANSIBrightWhiteColor",
]


def _keyed_archive(objects: List[Any]) -> bytes:
    return plistlib.dumps(
        {
            "$version": 100000,
            "$archiver": "NSKeyedArchiver",
            "$top": {"root": plistlib.UID(1)},
            "$objects": objects,
        },
        fmt=plistlib.FMT_BINARY,
        sort_keys=False,
    )


def archived_colour(hex_colour: str) -> bytes:
    """An archived sRGB NSColor, laid out the way AppKit archives one.

    ``NSComponents`` plus the sRGB colour space (``NSID`` 7) give the exact
    colour. ``NSRGB`` is the fallback older readers use.
    """
    r, g, b = (channel / 255 for channel in rgb(hex_colour))
    objects = [
        "$null",
        {
            "NSColorSpace": 1,
            "NSRGB": f"{r:.10g} {g:.10g} {b:.10g}".encode("ascii") + b"\x00",
            "NSComponents": f"{r:.10g} {g:.10g} {b:.10g} 1".encode("ascii"),
            "NSCustomColorSpace": plistlib.UID(2),
            "$class": plistlib.UID(4),
        },
        {"NSID": 7, "$class": plistlib.UID(3)},
        {"$classname": "NSColorSpace", "$classes": ["NSColorSpace", "NSObject"]},
        {"$classname": "NSColor", "$classes": ["NSColor", "NSObject"]},
    ]
    return _keyed_archive(objects)


def archived_font(postscript_name: str, size: float) -> bytes:
    objects = [
        "$null",
        {
            "NSSize": float(size),
            "NSfFlags": 16,
            "NSName": plistlib.UID(2),
            "$class": plistlib.UID(3),
        },
        postscript_name,
        {"$classname": "NSFont", "$classes": ["NSFont", "NSObject"]},
    ]
    return _keyed_archive(objects)


def build_profile(theme: Theme) -> Dict[str, Any]:
    profile: Dict[str, Any] = {
        "name": theme.profile_name,
        "type": "Window Settings",
        "ProfileCurrentVersion": 2.07,
        "BackgroundColor": archived_colour(theme.background),
        "TextColor": archived_colour(theme.foreground),
        "TextBoldColor": archived_colour(theme.foreground),
        "CursorColor": archived_colour(theme.cursor),
        "SelectionColor": archived_colour(theme.selection),
        "Font": archived_font(FONT_POSTSCRIPT, FONT_SIZE),
        "FontAntialias": True,
        "columnCount": 100,
        "rowCount": 28,
    }
    for key, colour in zip(_ANSI_KEYS, theme.ansi):
        profile[key] = archived_colour(colour)
    return profile


class TerminalApp(Terminal):
    label = "Terminal"

    def detect(self, env: Env) -> bool:
        return env.platform == "darwin"

    def skip_reason(self, env: Env) -> str:
        # Changing Apple's Terminal is the one step that edits an app's own
        # settings, so it is only done for someone who is actually using it.
        if env.platform == "darwin" and env.term_program != "Apple_Terminal":
            where = env.term_program or "something other than Apple's Terminal (or over ssh)"
            return (
                f"You are running this from {where}, so Apple's Terminal app is left alone. "
                "Run glowup from a Terminal window if you want that styled too."
            )
        return ""

    def profile_file(self, theme: Theme) -> bytes:
        """The profile as a ``.terminal`` file, which Terminal itself can import."""
        return plistlib.dumps(build_profile(theme), fmt=plistlib.FMT_XML)

    def plan(self, env: Env, theme: Theme, exists: Callable[[Path], bool]) -> List[Change]:
        name = theme.profile_name
        return [
            SetPrefs(
                domain=DOMAIN,
                path=terminal_plist(env),
                edits=[
                    (("Window Settings", name), build_profile(theme)),
                    (("Default Window Settings",), name),
                    (("Startup Window Settings",), name),
                ],
                group="Terminal",
                summary=f'add a profile called "{name}" and make it the default',
            )
        ]

    def next_step(self, theme: Theme, running: Optional[bool] = None) -> str:
        """What to expect, depending on whether Terminal is open right now."""
        importing = f'import the profile yourself: open ~/.glowup/"{theme.profile_name}.terminal"'
        if running is False:
            return f"Terminal: it is not open right now, so the new look is there the next time you open it. If it is not, {importing}"
        opener = "Terminal is open right now. It" if running else "Terminal: if it is open, it"
        return (
            f"{opener} reads some settings only when it starts, and may write its own copy back when it "
            "quits. Open a new window (Cmd-N). If that still looks the old way, quit Terminal (Cmd-Q) and "
            f"open it again. If the look is missing after that, {importing}"
        )
