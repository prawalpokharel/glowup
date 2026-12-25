"""Where glowup is allowed to look and write.

Everything glowup touches hangs off ``Env.home``. Setting ``GLOWUP_HOME``
points the whole tool at another folder (a sandbox): nothing outside that
folder is read or written, and no system command is run. The test suite and
`--dry-run` experiments rely on this.
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

from .errors import GlowupError

STATE_DIR_NAME = ".glowup"


@dataclass(frozen=True)
class Env:
    home: Path
    platform: str  # "darwin", "linux", or something we do not support
    sandbox: bool  # True when GLOWUP_HOME redirected us to a fake home
    zdotdir: Optional[Path] = None
    xdg_config: Optional[Path] = None
    shell: str = ""
    term_program: str = ""  # which terminal app the command was run from, if known

    @classmethod
    def from_environment(cls, environ: Optional[Mapping[str, str]] = None) -> "Env":
        environ = os.environ if environ is None else environ
        platform = environ.get("GLOWUP_PLATFORM") or sys.platform
        if platform.startswith("linux"):
            platform = "linux"

        override = environ.get("GLOWUP_HOME")
        if override is not None and not override.strip():
            raise GlowupError(
                "GLOWUP_HOME is set but empty.",
                "Point it at a test folder, or unset it (unset GLOWUP_HOME) to use your real home.",
            )
        if override:
            home = Path(override).expanduser()
            if not home.is_dir():
                raise GlowupError(
                    f"GLOWUP_HOME points at {home}, which is not a folder.",
                    "Create the folder first, or unset GLOWUP_HOME to use your real home.",
                )
            home = home.resolve()
            if home == Path.home().resolve():
                raise GlowupError(
                    "GLOWUP_HOME points at your real home folder.",
                    "Unset GLOWUP_HOME to run glowup for real, or point it at an empty test folder.",
                )
            # A sandbox ignores ZDOTDIR and XDG_CONFIG_HOME: they describe the
            # real home and would lead us out of the sandbox.
            return cls(
                home=home,
                platform=platform,
                sandbox=True,
                shell=environ.get("SHELL", ""),
                term_program=environ.get("TERM_PROGRAM", ""),
            )

        home = Path.home()
        zdotdir = environ.get("ZDOTDIR")
        xdg = environ.get("XDG_CONFIG_HOME")
        return cls(
            home=home,
            platform=platform,
            sandbox=False,
            zdotdir=Path(zdotdir) if zdotdir else None,
            xdg_config=Path(xdg) if xdg else None,
            shell=environ.get("SHELL", ""),
            term_program=environ.get("TERM_PROGRAM", ""),
        )

    # ---- well-known places -------------------------------------------------

    @property
    def state_dir(self) -> Path:
        return self.home / STATE_DIR_NAME

    @property
    def manifest_path(self) -> Path:
        return self.state_dir / "manifest.json"

    @property
    def zshrc(self) -> Path:
        return (self.zdotdir or self.home) / ".zshrc"

    @property
    def config_dir(self) -> Path:
        return self.xdg_config or (self.home / ".config")

    @property
    def fonts_dir(self) -> Path:
        if self.platform == "darwin":
            return self.home / "Library" / "Fonts"
        return self.home / ".local" / "share" / "fonts"

    @property
    def preferences_dir(self) -> Path:
        return self.home / "Library" / "Preferences"

    def app_installed(self, bundle_name: str) -> bool:
        """Is a macOS app present? In a sandbox only the fake home is checked."""
        places = [self.home / "Applications"]
        if not self.sandbox:
            places.append(Path("/Applications"))
        return any((place / bundle_name).exists() for place in places)

    def pretty(self, path: Path) -> str:
        """Show a path the way people expect to read it: ~/Library/Fonts."""
        try:
            return "~/" + str(Path(path).relative_to(self.home))
        except ValueError:
            return str(path)
