"""Ghostty: one theme file plus a marked block in its config."""
from __future__ import annotations

from pathlib import Path
from typing import Callable, List

from ..engine import AppendBlock, Change, WriteFile
from ..env import Env
from ..targets import ghostty_block_body, ghostty_configs, ghostty_dir
from ..themes import Theme
from .base import FONT_FAMILY, FONT_SIZE, Terminal, free_name


def build_theme_file(theme: Theme) -> str:
    lines = [f"# {theme.title}, installed by glowup. Removed by `glowup undo`."]
    lines += [f"palette = {index}={colour}" for index, colour in enumerate(theme.ansi)]
    lines += [
        f"background = {theme.background}",
        f"foreground = {theme.foreground}",
        f"cursor-color = {theme.cursor}",
        f"cursor-text = {theme.background}",
        f"selection-background = {theme.selection}",
        f"selection-foreground = {theme.foreground}",
    ]
    return "\n".join(lines) + "\n"


class Ghostty(Terminal):
    label = "Ghostty"

    def _dir(self, env: Env):
        return ghostty_dir(env)

    def detect(self, env: Env) -> bool:
        return self._dir(env).is_dir() or (
            env.platform == "darwin" and env.app_installed("Ghostty.app")
        )

    def config_files(self, env: Env) -> List[Path]:
        return ghostty_configs(env)

    def themes_dir(self, env: Env) -> Path:
        return self._dir(env) / "themes"

    def block_body(self, slug: str) -> str:
        return ghostty_block_body(slug)

    def plan(self, env: Env, theme: Theme, exists: Callable[[Path], bool]) -> List[Change]:
        newer, older = self.config_files(env)
        config = newer if newer.exists() else older
        # A theme file of yours that happens to share the name is left alone.
        theme_file = free_name(self.themes_dir(env), theme.slug, "", exists)
        return [
            WriteFile(
                path=theme_file,
                data=build_theme_file(theme).encode("utf-8"),
                group="Ghostty",
                summary=f"add the theme file {theme_file.name}",
            ),
            AppendBlock(
                path=config,
                body=self.block_body(theme_file.name),
                group="Ghostty",
                summary="add a marked block to the end of its config (theme and font)",
            ),
        ]

    def next_step(self, theme: Theme) -> str:
        return "Ghostty: open a new window, or reload the config from the Ghostty menu."
