#!/usr/bin/env python3
"""Render the README's before/after pictures into examples/.

These are drawings made from the theme definitions and the bundled font, so
they always match what the code installs. They are mock-ups of a terminal
window, not screenshots. Needs Pillow (`pip install pillow`); glowup itself
does not.

    python tools/render_previews.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from glowup.themes import THEMES, Theme  # noqa: E402

FONTS = ROOT / "src" / "glowup" / "assets" / "fonts"
OUT = ROOT / "examples"

SCALE = 2
W, H = 760, 430          # one terminal window, in points
PAD = 28                 # space around a window
TITLE_H = 30
FONT_SIZE = 14
LINE_H = 21

# The stock macOS look ("Basic" profile): black on white in a system mono font.
STOCK_FONT_CANDIDATES = [
    "/System/Library/Fonts/SFNSMono.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "/System/Library/Fonts/Monaco.ttf",
]


def font(path, size=FONT_SIZE):
    return ImageFont.truetype(str(path), size * SCALE)


def stock_font():
    for candidate in STOCK_FONT_CANDIDATES:
        if Path(candidate).exists():
            return font(candidate)
    return font(FONTS / "JetBrainsMonoNerdFont-Regular.ttf")


def window(draw, x, y, bg, bar, title, title_colour, dark):
    s = SCALE
    box = (x * s, y * s, (x + W) * s, (y + H) * s)
    draw.rounded_rectangle(box, radius=11 * s, fill=bg, outline="#00000030" if not dark else "#ffffff22", width=s)
    draw.rounded_rectangle((x * s, y * s, (x + W) * s, (y + TITLE_H) * s), radius=11 * s, fill=bar)
    draw.rectangle((x * s, (y + TITLE_H - 11) * s, (x + W) * s, (y + TITLE_H) * s), fill=bar)
    for i, colour in enumerate(("#ff5f57", "#febc2e", "#28c840")):
        cx, cy = (x + 18 + i * 20) * s, (y + TITLE_H / 2) * s
        draw.ellipse((cx - 6 * s, cy - 6 * s, cx + 6 * s, cy + 6 * s), fill=colour)
    ui = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 13 * s)
    width = draw.textlength(title, font=ui)
    draw.text(((x + W / 2) * s - width / 2, (y + 7) * s), title, font=ui, fill=title_colour)


def write_lines(draw, x, y, lines, regular, bold, default):
    """lines: list of lists of (text, colour, is_bold) segments."""
    s = SCALE
    cell = regular.getlength("M")
    for row, segments in enumerate(lines):
        col = 0
        for text, colour, is_bold in segments:
            draw.text(
                ((x + 16) * s + col * cell, (y + TITLE_H + 12 + row * LINE_H) * s),
                text,
                font=bold if is_bold else regular,
                fill=colour or default,
            )
            col += len(text)


def draw_before(draw, x, y):
    fg = "#000000"
    regular = stock_font()
    window(draw, x, y, "#ffffff", "#e8e6e8", "alex \u2014 -zsh \u2014 80\u00d724", "#4d4d4d", dark=False)
    p = "alex@MacBook-Air"
    lines = [
        [("Last login: Fri Dec  4 09:41:07 on ttys000", fg, False)],
        [(f"{p} ~ % cd Desktop/my-project", fg, False)],
        [(f"{p} my-project % git status", fg, False)],
        [("On branch main", fg, False)],
        [("nothing to commit, working tree clean", fg, False)],
        [(f"{p} my-project % ls -l", fg, False)],
        [("total 16", fg, False)],
        [("-rw-r--r--  1 alex  staff  1204 Dec  3 18:02 README.md", fg, False)],
        [("-rw-r--r--  1 alex  staff   310 Dec  3 17:40 notes.txt", fg, False)],
        [("drwxr-xr-x  9 alex  staff   288 Dec  2 11:15 photos", fg, False)],
        [("drwxr-xr-x  5 alex  staff   160 Dec  3 18:01 site", fg, False)],
        [(f"{p} my-project % gti status", fg, False)],
        [("zsh: command not found: gti", fg, False)],
        [(f"{p} my-project % ", fg, False), ("\u2588", "#7f7f7f", False)],
    ]
    write_lines(draw, x, y, lines, regular, regular, fg)


def draw_after(draw, x, y, theme: Theme):
    a, fg, bg = theme.ansi, theme.foreground, theme.background
    regular = font(FONTS / "JetBrainsMonoNerdFont-Regular.ttf")
    bold = font(FONTS / "JetBrainsMonoNerdFont-Bold.ttf")
    bar = a[0] if theme.dark else a[0]
    window(draw, x, y, bg, bar, theme.profile_name, fg, dark=theme.dark)
    grey = a[8]

    def prompt_line():
        return [("\uf07c  ~/Desktop/my-project", a[4], True), ("  \ue0a0 main", a[5], False)]

    def arrow(ok=True):
        return ("\u276f ", a[2] if ok else a[1], False)

    lines = [
        [("  \uf005  Your terminal got a glowup.", a[5], True), (" Five commands to try:", fg, False)],
        [],
        [("    ll        ", a[2], True), ("     see what is in this folder", fg, False)],
        [("    cd Desktop", a[2], True), ("     go into a folder", fg, False)],
        [("    ..        ", a[2], True), ("     go back up one folder", fg, False)],
        [("    open .    ", a[2], True), ("     show this folder in Finder", fg, False)],
        [("    starter   ", a[2], True), ("     show this list again", fg, False)],
        [],
        prompt_line(),
        [arrow(), ("ll", a[2], False)],
        [("-rw-r--r--  1 alex  staff   1.2K Dec  3 18:02 README.md", fg, False)],
        [("drwxr-xr-x  9 alex  staff   288B Dec  2 11:15 ", fg, False), ("photos", a[4], True)],
        [("drwxr-xr-x  5 alex  staff   160B Dec  3 18:01 ", fg, False), ("site", a[4], True)],
        [],
        prompt_line(),
        [arrow(), ("git", a[2], False), (" st", fg, False), ("atus", grey, False), ("\u2588", theme.cursor, False)],
    ]
    # Put the block cursor right after what was typed, before the grey suggestion.
    lines[-1] = [arrow(), ("git", a[2], False), (" st", fg, False), ("atus", grey, False)]
    write_lines(draw, x, y, lines, regular, bold, fg)
    cell = regular.getlength("M")
    cx = (x + 16) * SCALE + 8 * cell
    cy = (y + TITLE_H + 12 + 15 * LINE_H) * SCALE
    draw.rectangle((cx, cy + 2 * SCALE, cx + 2 * SCALE, cy + (LINE_H - 3) * SCALE), fill=theme.cursor)


def canvas(columns, backdrop):
    width = (PAD + (W + PAD) * columns) * SCALE
    height = (PAD * 2 + H + 34) * SCALE
    image = Image.new("RGB", (width, height), backdrop)
    return image, ImageDraw.Draw(image, "RGBA")


def label(draw, x, text, colour):
    ui = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 15 * SCALE)
    width = draw.textlength(text, font=ui)
    draw.text(((x + W / 2) * SCALE - width / 2, (PAD + H + 12) * SCALE), text, font=ui, fill=colour)


def save(image, name):
    OUT.mkdir(exist_ok=True)
    final = image.resize((image.width * 3 // 4, image.height * 3 // 4), Image.LANCZOS)
    final.save(OUT / name, optimize=True)
    print(f"wrote examples/{name}  {final.width}x{final.height}")


def main() -> int:
    backdrop, ink = "#eceaf1", "#3c3a47"

    image, draw = canvas(1, backdrop)
    draw_before(draw, PAD, PAD)
    label(draw, PAD, "before: the default macOS terminal", ink)
    save(image, "before.png")

    for theme in THEMES.values():
        image, draw = canvas(1, backdrop)
        draw_after(draw, PAD, PAD, theme)
        label(draw, PAD, f"after: glowup --theme {theme.key}", ink)
        save(image, f"after-{theme.key}.png")

        image, draw = canvas(2, backdrop)
        draw_before(draw, PAD, PAD)
        draw_after(draw, PAD * 2 + W, PAD, theme)
        label(draw, PAD, "before", ink)
        label(draw, PAD * 2 + W, f"after: glowup --theme {theme.key}", ink)
        save(image, f"before-after-{theme.key}.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
