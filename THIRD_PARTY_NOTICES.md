# Third-party notices

glowup's own code is MIT licensed (see `LICENSE`). It bundles the files below,
unmodified, so that it never has to download anything. Each one is fetched by
`tools/vendor.py` from a pinned release and checked against a SHA-256, and the
per-file checksums in `src/glowup/assets/checksums.json` are verified again
every time glowup runs.

| What | Version | Licence | Source | Licence text in this repo |
|---|---|---|---|---|
| JetBrainsMono Nerd Font (Regular, Bold) | Nerd Fonts v3.5.1 (JetBrains Mono 2.304) | SIL Open Font License 1.1 | https://github.com/ryanoasis/nerd-fonts | `src/glowup/assets/fonts/OFL.txt` |
| zsh-autosuggestions | v0.7.1 | MIT | https://github.com/zsh-users/zsh-autosuggestions | `src/glowup/assets/plugins/zsh-autosuggestions/LICENSE` |
| zsh-syntax-highlighting | 0.8.0 | BSD 3-Clause | https://github.com/zsh-users/zsh-syntax-highlighting | `src/glowup/assets/plugins/zsh-syntax-highlighting/COPYING.md` |

The Nerd Font adds icon glyphs from several icon sets to JetBrains Mono. The
list of those sets and their licences is in the Nerd Fonts repository:
https://github.com/ryanoasis/nerd-fonts/blob/v3.5.1/license-audit.md

When glowup installs these files on your computer, the licence texts are
copied next to them in `~/.glowup/`.

## Colour palettes

The five themes use colour values from these colour schemes. Their authors publish them
under the MIT licence (Gruvbox states MIT/X11 in its README).
glowup is not affiliated with or endorsed by any of them.

| glowup theme | Colour scheme | Source |
|---|---|---|
| `tokyo` | Tokyo Night by enkia | https://github.com/tokyo-night/tokyo-night-vscode-theme |
| `catppuccin` | Catppuccin Mocha | https://github.com/catppuccin/catppuccin |
| `dracula` | Dracula by Zeno Rocha | https://github.com/dracula/dracula-theme |
| `gruvbox` | Gruvbox Dark by Pavel Pertsev | https://github.com/morhetz/gruvbox |
| `dawn` | Rosé Pine Dawn | https://github.com/rose-pine/rose-pine-theme |
