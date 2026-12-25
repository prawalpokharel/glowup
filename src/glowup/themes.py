"""The curated colour themes.

Each palette comes from an MIT-licensed colour scheme. See
THIRD_PARTY_NOTICES.md for credits. Colours are plain "#rrggbb" strings.
``ansi`` is the usual 16 terminal colours: black, red, green, yellow, blue,
magenta, cyan, white, then the bright versions in the same order.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class Theme:
    key: str
    title: str
    tagline: str
    dark: bool
    background: str
    foreground: str
    cursor: str
    selection: str
    ansi: Tuple[str, ...]
    credit: str

    @property
    def profile_name(self) -> str:
        """The name of the profile glowup adds to terminal apps."""
        return f"Glowup {self.key.capitalize()}"

    @property
    def slug(self) -> str:
        return f"glowup-{self.key}"


def rgb(hex_colour: str) -> Tuple[int, int, int]:
    h = hex_colour.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


_THEMES: List[Theme] = [
    Theme(
        key="tokyo",
        title="Tokyo Night",
        tagline="deep navy with neon accents",
        dark=True,
        background="#1a1b26",
        foreground="#c0caf5",
        cursor="#c0caf5",
        selection="#283457",
        ansi=(
            "#15161e", "#f7768e", "#9ece6a", "#e0af68",
            "#7aa2f7", "#bb9af7", "#7dcfff", "#a9b1d6",
            "#414868", "#f7768e", "#9ece6a", "#e0af68",
            "#7aa2f7", "#bb9af7", "#7dcfff", "#c0caf5",
        ),
        credit="Tokyo Night by enkia",
    ),
    Theme(
        key="catppuccin",
        title="Catppuccin Mocha",
        tagline="soft pastels on warm charcoal",
        dark=True,
        background="#1e1e2e",
        foreground="#cdd6f4",
        cursor="#f5e0dc",
        selection="#585b70",
        ansi=(
            "#45475a", "#f38ba8", "#a6e3a1", "#f9e2af",
            "#89b4fa", "#f5c2e7", "#94e2d5", "#bac2de",
            "#585b70", "#f38ba8", "#a6e3a1", "#f9e2af",
            "#89b4fa", "#f5c2e7", "#94e2d5", "#a6adc8",
        ),
        credit="Catppuccin Mocha by the Catppuccin org",
    ),
    Theme(
        key="dracula",
        title="Dracula",
        tagline="the classic purple and pink",
        dark=True,
        background="#282a36",
        foreground="#f8f8f2",
        cursor="#f8f8f2",
        selection="#44475a",
        ansi=(
            "#21222c", "#ff5555", "#50fa7b", "#f1fa8c",
            "#bd93f9", "#ff79c6", "#8be9fd", "#f8f8f2",
            "#6272a4", "#ff6e6e", "#69ff94", "#ffffa5",
            "#d6acff", "#ff92df", "#a4ffff", "#ffffff",
        ),
        credit="Dracula by Zeno Rocha",
    ),
    Theme(
        key="gruvbox",
        title="Gruvbox Dark",
        tagline="retro, warm and easy on the eyes",
        dark=True,
        background="#282828",
        foreground="#ebdbb2",
        cursor="#ebdbb2",
        selection="#504945",
        ansi=(
            "#282828", "#cc241d", "#98971a", "#d79921",
            "#458588", "#b16286", "#689d6a", "#a89984",
            "#928374", "#fb4934", "#b8bb26", "#fabd2f",
            "#83a598", "#d3869b", "#8ec07c", "#ebdbb2",
        ),
        credit="Gruvbox by Pavel Pertsev",
    ),
    Theme(
        key="dawn",
        title="Rosé Pine Dawn",
        tagline="a calm light theme for bright rooms",
        dark=False,
        background="#faf4ed",
        foreground="#575279",
        cursor="#575279",
        selection="#dfdad9",
        ansi=(
            "#f2e9e1", "#b4637a", "#286983", "#ea9d34",
            "#56949f", "#907aa9", "#d7827e", "#575279",
            "#9893a5", "#b4637a", "#286983", "#ea9d34",
            "#56949f", "#907aa9", "#d7827e", "#575279",
        ),
        credit="Rosé Pine Dawn by the Rosé Pine team",
    ),
]

THEMES: Dict[str, Theme] = {t.key: t for t in _THEMES}
DEFAULT_THEME = "tokyo"

# Friendly spellings people are likely to type.
ALIASES = {
    "tokyonight": "tokyo",
    "tokyo-night": "tokyo",
    "mocha": "catppuccin",
    "cat": "catppuccin",
    "rosepine": "dawn",
    "rose-pine": "dawn",
    "light": "dawn",
}


def find_theme(name: str) -> Theme:
    from .errors import GlowupError

    key = name.strip().lower()
    key = ALIASES.get(key, key)
    if key.isdigit() and 1 <= int(key) <= len(_THEMES):
        return _THEMES[int(key) - 1]
    if key in THEMES:
        return THEMES[key]
    raise GlowupError(
        f"There is no theme called '{name}'.",
        "Pick one of: " + ", ".join(THEMES) + ".",
    )
