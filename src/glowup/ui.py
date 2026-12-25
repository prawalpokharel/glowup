"""Printing: colours, theme swatches, and plain-English messages."""
from __future__ import annotations

import os
import sys
from typing import List, Optional, TextIO

from .themes import Theme, rgb


class Printer:
    def __init__(self, stream: Optional[TextIO] = None, colour: Optional[bool] = None) -> None:
        self.stream = stream or sys.stdout
        if colour is None:
            colour = (
                hasattr(self.stream, "isatty")
                and self.stream.isatty()
                and "NO_COLOR" not in os.environ
                and os.environ.get("TERM") != "dumb"
            )
        self.colour = colour
        self.truecolor = os.environ.get("COLORTERM", "") in ("truecolor", "24bit")

    # -- low level -------------------------------------------------------------

    def out(self, text: str = "") -> None:
        print(text, file=self.stream)

    def style(self, text: str, *codes: str) -> str:
        if not self.colour or not codes:
            return text
        return f"\033[{';'.join(codes)}m{text}\033[0m"

    def bold(self, text: str) -> str:
        return self.style(text, "1")

    def dim(self, text: str) -> str:
        return self.style(text, "2")

    def green(self, text: str) -> str:
        return self.style(text, "32")

    def red(self, text: str) -> str:
        return self.style(text, "31")

    def yellow(self, text: str) -> str:
        return self.style(text, "33")

    def _colour_code(self, hex_colour: str, background: bool) -> str:
        r, g, b = rgb(hex_colour)
        lead = "48" if background else "38"
        if self.truecolor:
            return f"{lead};2;{r};{g};{b}"
        return f"{lead};5;{nearest_256(r, g, b)}"

    def paint(self, text: str, fg: str, bg: str, bold: bool = False) -> str:
        codes = [self._colour_code(fg, False), self._colour_code(bg, True)]
        if bold:
            codes.insert(0, "1")
        return self.style(text, *codes)

    # -- pieces ----------------------------------------------------------------

    def swatch(self, theme: Theme, width: int = 46) -> List[str]:
        """A three-line miniature of the terminal in this theme."""
        if not self.colour:
            return []
        bg = theme.background

        def row(parts: List[tuple]) -> str:
            used = sum(len(text) for text, _fg, _bold in parts)
            parts = parts + [(" " * max(0, width - used), theme.foreground, False)]
            return "".join(self.paint(text, fg, bg, bold) for text, fg, bold in parts)

        a = theme.ansi
        return [
            row([("  ~/Desktop/my-project", a[4], True), ("  on main", a[5], False)]),
            row([("  > ", a[2], False), ("git", a[2], False), (" status ", theme.foreground, False),
                 ("--short", a[8], False)]),
            row([("  ", theme.foreground, False)]
                + [("\u25cf ", a[i], False) for i in (1, 3, 2, 6, 4, 5)]),
        ]


def nearest_256(r: int, g: int, b: int) -> int:
    """Closest colour in the 256-colour palette, for terminals without 24-bit colour."""
    levels = (0, 95, 135, 175, 215, 255)

    def closest(value: int) -> int:
        return min(range(6), key=lambda i: abs(levels[i] - value))

    ri, gi, bi = closest(r), closest(g), closest(b)
    cube = (levels[ri], levels[gi], levels[bi])
    cube_index = 16 + 36 * ri + 6 * gi + bi
    grey_step = max(0, min(23, round((((r + g + b) / 3) - 8) / 10)))
    grey = 8 + 10 * grey_step
    cube_dist = sum((c - v) ** 2 for c, v in zip(cube, (r, g, b)))
    grey_dist = sum((grey - v) ** 2 for v in (r, g, b))
    return 232 + grey_step if grey_dist < cube_dist else cube_index
