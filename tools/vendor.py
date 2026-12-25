#!/usr/bin/env python3
"""Fetch the third-party files that glowup bundles.

This is a development tool. End users never run it and glowup itself never
touches the network: everything below is committed into the package.

Every download is pinned to a release tag and checked against a SHA-256
recorded here. A mismatch stops the script before anything is written.

    python tools/vendor.py            # fetch + verify + write into src/glowup/assets
    python tools/vendor.py --print    # print the hashes of what upstream serves
"""
from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "src" / "glowup" / "assets"

NERD_FONTS_TAG = "v3.5.1"
NF_RELEASE = f"https://github.com/ryanoasis/nerd-fonts/releases/download/{NERD_FONTS_TAG}"

# (tarball url, sha256, {member path inside the archive: destination})
ARCHIVES = [
    (
        # This hash is the one upstream publishes in the release's SHA-256.txt.
        f"{NF_RELEASE}/JetBrainsMono.tar.xz",
        "04d5e8f903693f9dd13e16f867e994834e681eb3c72c0d337a770dcda09010cf",
        {
            "JetBrainsMonoNerdFont-Regular.ttf": "fonts/JetBrainsMonoNerdFont-Regular.ttf",
            "JetBrainsMonoNerdFont-Bold.ttf": "fonts/JetBrainsMonoNerdFont-Bold.ttf",
            "OFL.txt": "fonts/OFL.txt",
        },
    ),
    (
        "https://codeload.github.com/zsh-users/zsh-autosuggestions/tar.gz/refs/tags/v0.7.1",
        "0df7affff21cd87ed298e6a3970ed08a1dd66a6efa676454ee5b091ad503badf",
        {
            "zsh-autosuggestions.zsh": "plugins/zsh-autosuggestions/zsh-autosuggestions.zsh",
            "LICENSE": "plugins/zsh-autosuggestions/LICENSE",
        },
    ),
    (
        "https://codeload.github.com/zsh-users/zsh-syntax-highlighting/tar.gz/refs/tags/0.8.0",
        "5981c19ebaab027e356fe1ee5284f7a021b89d4405cc53dc84b476c3aee9cc32",
        {
            "zsh-syntax-highlighting.zsh": "plugins/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh",
            ".version": "plugins/zsh-syntax-highlighting/.version",
            ".revision-hash": "plugins/zsh-syntax-highlighting/.revision-hash",
            "highlighters/main/main-highlighter.zsh": "plugins/zsh-syntax-highlighting/highlighters/main/main-highlighter.zsh",
            "highlighters/brackets/brackets-highlighter.zsh": "plugins/zsh-syntax-highlighting/highlighters/brackets/brackets-highlighter.zsh",
            "COPYING.md": "plugins/zsh-syntax-highlighting/COPYING.md",
        },
    ),
]


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "glowup-vendor"})
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310 (https only)
        return resp.read()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def main() -> int:
    print_only = "--print" in sys.argv
    out: dict[str, bytes] = {}
    bad = False

    for url, want, members in ARCHIVES:
        data = fetch(url)
        got = sha(data)
        if print_only:
            print(f"{got}  {url}")
        elif got != want:
            print(f"CHECKSUM MISMATCH {url}\n  want {want}\n  got  {got}")
            bad = True
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
            for member in tar.getmembers():
                if not member.isfile():
                    continue
                # GitHub source tarballs wrap everything in one top folder.
                inner = member.name.removeprefix("./")
                if inner not in members and "/" in inner:
                    inner = inner.split("/", 1)[1]
                if inner in members:
                    out[members[inner]] = tar.extractfile(member).read()
        missing = set(members.values()) - set(out)
        if missing:
            print(f"archive {url} is missing {sorted(missing)}")
            bad = True

    if print_only:
        return 0
    if bad:
        print("\nNothing was written.")
        return 1

    for dest, data in out.items():
        path = ASSETS / dest
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    # Per-file checksums, verified by glowup before it installs anything.
    sums = {dest: sha(data) for dest, data in out.items()}
    # glowup's own shell setup is checked the same way as the vendored files.
    sums["zsh/init.zsh"] = sha((ASSETS / "zsh" / "init.zsh").read_bytes())
    sums = dict(sorted(sums.items()))
    (ASSETS / "checksums.json").write_text(json.dumps(sums, indent=2) + "\n")
    print(f"wrote {len(out)} files and checksums.json into {ASSETS}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
