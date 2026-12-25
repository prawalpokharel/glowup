#!/usr/bin/env python3
"""Render docs/demo.gif: before, `glowup --theme tokyo`, after, `glowup undo`.

Like the pictures in examples/, this is drawn from the theme definitions and
the bundled font. It is an illustration, not a screen recording, and the
command output in it is shortened to fit. Needs Pillow.

    python tools/render_demo.py
"""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_previews as rp  # noqa: E402
from glowup.themes import THEMES  # noqa: E402

OUT = rp.ROOT / "docs" / "demo.gif"
THEME = THEMES["tokyo"]
BACKDROP, INK = "#eceaf1", "#3c3a47"
PROMPT = "alex@MacBook-Air ~ % "
CURSOR = "█"


def mark_as_illustration(image, draw):
    """Every frame says what it is, so nobody takes the demo for a recording."""
    from PIL import ImageFont

    small = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 11 * rp.SCALE)
    text = "illustration \u00b7 output shortened"
    width = draw.textlength(text, font=small)
    draw.text((image.width - width - rp.PAD * rp.SCALE, (rp.PAD + rp.H + 15) * rp.SCALE), text, font=small, fill="#8a8798")


def stock_frame(lines, caption):
    """The default macOS terminal showing plain black-on-white lines."""
    image, draw = rp.canvas(1, BACKDROP)
    regular = rp.stock_font()
    rp.window(draw, rp.PAD, rp.PAD, "#ffffff", "#e8e6e8", "alex — -zsh — 80×24", "#4d4d4d", dark=False)
    rows = [[(text, "#000000", False)] for text in lines]
    rows[-1].append((CURSOR, "#7f7f7f", False))
    rp.write_lines(draw, rp.PAD, rp.PAD, rows, regular, regular, "#000000")
    rp.label(draw, rp.PAD, caption, INK)
    mark_as_illustration(image, draw)
    return image


def themed_frame(rows, caption):
    """The terminal after glowup: theme colours and the bundled font."""
    a, fg = THEME.ansi, THEME.foreground
    image, draw = rp.canvas(1, BACKDROP)
    regular = rp.font(rp.FONTS / "JetBrainsMonoNerdFont-Regular.ttf")
    bold = rp.font(rp.FONTS / "JetBrainsMonoNerdFont-Bold.ttf")
    rp.window(draw, rp.PAD, rp.PAD, THEME.background, a[0], THEME.profile_name, fg, dark=True)
    rows = [list(row) for row in rows]
    rows[-1].append((CURSOR, THEME.cursor, False))
    rp.write_lines(draw, rp.PAD, rp.PAD, rows, regular, bold, fg)
    rp.label(draw, rp.PAD, caption, INK)
    mark_as_illustration(image, draw)
    return image


def build():
    """Return a list of (image, milliseconds)."""
    a, fg, grey = THEME.ansi, THEME.foreground, THEME.ansi[8]
    frames = []
    login = "Last login: Fri Dec  4 09:41:07 on ttys000"

    # 1. Before.
    frames.append((stock_frame([login, PROMPT], "before: the default macOS terminal"), 1500))

    # 2. Type the command.
    command = "glowup --theme tokyo"
    for i in range(1, len(command) + 1):
        frames.append((stock_frame([login, PROMPT + command[:i]], "one command"), 70))
    frames.append((stock_frame([login, PROMPT + command], "one command"), 400))

    # 3. glowup lists what it will change and asks.
    plan = [
        login,
        PROMPT + command,
        "Here is everything glowup will do (theme: Tokyo Night)",
        "",
        "   1. Font:      add JetBrainsMono Nerd Font to ~/Library/Fonts",
        "   2. Shell:     add 4 marked lines to the end of ~/.zshrc",
        '   3. Terminal:  add a profile called "Glowup Tokyo" and make it the default',
        "   4. Glowup:    create ~/.glowup (your backups, the undo record)",
        "",
        "  No sudo. No downloads. Nothing outside this list is touched.",
        "  Every changed file is backed up first.",
        "",
    ]
    frames.append((stock_frame(plan + ["Go ahead? [y/N] "], "it shows every change and asks first"), 2300))
    frames.append((stock_frame(plan + ["Go ahead? [y/N] y"], "it shows every change and asks first"), 500))
    done = plan + ["Go ahead? [y/N] y", "", "Done. Your terminal now has the Tokyo Night look."]
    frames.append((stock_frame(done, "it shows every change and asks first"), 1100))

    # 4. After: a new window.
    def prompt_line():
        return [("  ~", a[4], True)]

    def arrow():
        return ("❯ ", a[2], False)

    banner = [
        [("    Your terminal got a glowup.", a[5], True), (" Five commands to try:", fg, False)],
        [],
        [("    ll        ", a[2], True), ("     see what is in this folder", fg, False)],
        [("    cd Desktop", a[2], True), ("     go into a folder", fg, False)],
        [("    ..        ", a[2], True), ("     go back up one folder", fg, False)],
        [("    open .    ", a[2], True), ("     show this folder in Finder", fg, False)],
        [("    starter   ", a[2], True), ("     show this list again", fg, False)],
        [],
        prompt_line(),
    ]
    after = "after: every new window looks like this"
    frames.append((themed_frame(banner + [[arrow()]], after), 2400))

    # 5. Undo, typed with a grey suggestion ahead of the cursor.
    undo = "glowup undo"
    for i in range(1, len(undo) + 1):
        typed = undo[:i]
        if i <= 6:
            segments = [arrow(), (typed, a[2] if i == 6 else a[1], False)]
        else:
            segments = [arrow(), ("glowup", a[2], False), (typed[6:], fg, False)]
        frames.append((themed_frame(banner + [segments], "changed your mind?"), 80))
    typed_undo = [arrow(), ("glowup", a[2], False), (" undo", fg, False)]
    frames.append((themed_frame(banner + [typed_undo], "changed your mind?"), 500))

    ok = ("  ok  ", a[2], False)
    result = [
        prompt_line(),
        typed_undo,
        [ok, ("Terminal settings: glowup's profile removed, your default put back", fg, False)],
        [ok, ("~/.zshrc: restored exactly as it was", fg, False)],
        [ok, ("~/Library/Fonts/JetBrainsMonoNerdFont-Bold.ttf: removed", fg, False)],
        [ok, ("~/Library/Fonts/JetBrainsMonoNerdFont-Regular.ttf: removed", fg, False)],
        [ok, ("~/.glowup: removed", fg, False)],
        [],
        [("All undone.", a[2], False), (" Every file was checked and is back exactly as it was.", fg, False)],
        [],
        prompt_line(),
        [arrow()],
    ]
    frames.append((themed_frame(result, "one command puts everything back"), 2300))

    # 6. Back to the start.
    frames.append((stock_frame([login.replace("09:41:07", "09:42:30"), PROMPT], "back to exactly how it was"), 2200))
    return frames


def main() -> int:
    frames = build()
    width = 880
    small = []
    for image, _ms in frames:
        height = round(image.height * width / image.width)
        small.append(image.resize((width, height), Image.LANCZOS))
    # One shared palette keeps the file small and stops colours flickering.
    sheet = Image.new("RGB", (width, small[0].height * 4))
    for slot, index in enumerate((0, 25, 28, len(small) - 2)):
        sheet.paste(small[index], (0, slot * small[0].height))
    palette = sheet.quantize(colors=255, method=Image.Quantize.MAXCOVERAGE, dither=Image.Dither.NONE)
    paletted = [frame.quantize(palette=palette, dither=Image.Dither.NONE) for frame in small]
    OUT.parent.mkdir(exist_ok=True)
    paletted[0].save(
        OUT,
        save_all=True,
        append_images=paletted[1:],
        duration=[ms for _image, ms in frames],
        loop=0,
        optimize=False,
        disposal=1,
    )
    total = sum(ms for _image, ms in frames) / 1000
    print(f"wrote {OUT.relative_to(rp.ROOT)}  {width}x{small[0].height}  {len(frames)} frames  "
          f"{total:.1f}s  {OUT.stat().st_size / 1e6:.2f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
