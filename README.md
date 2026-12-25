# glowup

**One command turns the plain white Mac terminal into a good-looking, friendlier one. One command puts it back exactly as it was.**

```bash
pipx install git+https://github.com/prawalpokharel/glowup
```

```bash
glowup
```

![glowup demo: the default terminal, one command, the new look, then undo](docs/demo.gif)

<sub>The demo is an illustration drawn from the real themes and font, not a screen recording. The new look appears in new terminal windows, and the output shown is shortened.</sub>

`glowup` shows you five looks, lists every change it is about to make, and asks before touching anything. Changed your mind? `glowup undo`.

No pipx? See the next section. It needs nothing but what comes with a Mac.

## Never used a terminal? Start here

1. **Open Terminal.** Press Cmd+Space, type `Terminal`, press Return. A white window with some text appears. You type a line, then press Return to run it.
2. **Check that Python is there.** Paste this line and press Return:

   ```bash
   python3 --version
   ```

   If a window pops up offering to install the "command line developer tools", click Install. They are Apple's own free tools. Wait for it to finish (a few minutes), then run the line again. You should see something like `Python 3.9.6`.
3. **Install glowup into its own folder.** These two lines put it in a folder called `glowup-app` in your home folder and nowhere else:

   ```bash
   python3 -m venv ~/glowup-app
   ```

   ```bash
   ~/glowup-app/bin/pip install git+https://github.com/prawalpokharel/glowup
   ```

4. **Look before you leap.** This prints everything glowup would change and changes nothing:

   ```bash
   ~/glowup-app/bin/glowup --dry-run
   ```

5. **Run it.** Pick a look, read the list, type `y`:

   ```bash
   ~/glowup-app/bin/glowup
   ```

6. **Open a new window** with Cmd+N to see the result. From that new window, plain `glowup undo` puts everything back.

To remove glowup itself afterwards, run `glowup undo` first, then drag the `glowup-app` folder from your home folder to the Trash.

## First run

Start with a dry run. It prints every change glowup would make on your machine and changes nothing.

```bash
glowup --dry-run
```

If the list looks right, run `glowup`, pick a look, and answer `y`. Then open a new terminal window (Cmd-N) to see it. If anything looks off, `glowup undo` puts it all back, and `glowup status` shows what is in place at any time.

## The five looks

| | |
|---|---|
| `glowup --theme tokyo` | ![Tokyo Night](examples/after-tokyo.png) |
| `glowup --theme catppuccin` | ![Catppuccin Mocha](examples/after-catppuccin.png) |
| `glowup --theme dracula` | ![Dracula](examples/after-dracula.png) |
| `glowup --theme gruvbox` | ![Gruvbox Dark](examples/after-gruvbox.png) |
| `glowup --theme dawn` | ![Rosé Pine Dawn](examples/after-dawn.png) |

Side-by-side versions are in [`examples/`](examples) (`before-after-<theme>.png`). These pictures are drawn by `tools/render_previews.py` from the same theme definitions and font that glowup installs. They are mock-ups of a terminal window, not screenshots. The demo at the top is drawn the same way by `tools/render_demo.py`, with the command output shortened to fit.

## What you get

- **A colour theme and a font.** JetBrainsMono Nerd Font (open licence, bundled) with the theme's colours.
- **A prompt that tells you where you are.** Your folder, your git branch, and an arrow that turns red when the last command failed.
- **Help as you type.** Commands are coloured while you type them (red means "that is not a command"), and grey suggestions from your history appear. Press the right arrow to accept one.
- **A few short commands.** `ll` (list files), `la` (including hidden ones), `..` (go up a folder), `home`, `desktop`, `downloads`, `show` (open this folder in Finder), `cls` (clear).
- **A welcome message** with five commands to try. Type `starter` to see it again, `starter off` to hide it.
- **Plain-English errors.** A mistyped command says "Hmm, 'gti' is not a command this computer knows" in place of zsh's usual message.

## Commands

```text
glowup                  pick a look, see exactly what will change, then confirm
glowup --theme tokyo    skip the picker
glowup --dry-run        print every planned change and stop
glowup status           what is set up right now
glowup undo             put everything back exactly as it was
glowup repair           clean up when the undo record is lost or cannot be trusted
glowup themes           list the looks
```

Run `glowup` again with another theme to switch. It undoes the current look first, so undo always goes back to your original setup, never to a half-way state.

## Exactly what gets changed

Nothing else on your computer is touched. `glowup --dry-run` prints this same list with the exact lines and file sizes for your machine.

| What | Where | How undo reverses it |
|---|---|---|
| Two font files | `~/Library/Fonts/` | The files are deleted. If a font file of that name is already there, glowup leaves it alone and never deletes it. |
| Four lines, inside a marked block | The end of `~/.zshrc` (created if you have none) | The file is cut back to its original length, in place, so it is byte for byte what it was. A file glowup created is deleted. |
| A new profile, and the "default profile" setting. Only when you run glowup from Apple's Terminal. | Terminal's settings (`com.apple.Terminal`) | The profile is removed by its name, even if you changed it since (your changed version is saved first). Your previous default is put back, unless you picked another one since. |
| A profile file, only if you have iTerm2 | `~/Library/Application Support/iTerm2/DynamicProfiles/glowup.json` | The file is deleted. iTerm2's own settings are never edited. |
| A theme file and a marked block, only if you have Ghostty | `~/.config/ghostty/themes/` and `~/.config/ghostty/config` | The theme file is deleted and your config is cut back to its original length. |
| glowup's own folder | `~/.glowup/` (prompt, plugins, your backups, the undo record) | It is taken apart file by file. Each file is deleted only if its checksum shows glowup wrote it. Anything else found in there is moved to `~/glowup-kept-files/`. |

glowup never replaces a file. If a file with the name it wants already exists (say you have your own `glowup.json`), it uses another name such as `glowup-2.json`. A read-only or locked `.zshrc` is refused with a plain message before anything changes.

This is the whole block that goes into `~/.zshrc`:

```zsh
# >>> glowup >>>
# Added by glowup. Remove with: glowup undo
if [ -r "$HOME/.glowup/init.zsh" ]; then
  if zsh -n "$HOME/.glowup/init.zsh" 2>/dev/null; then source "$HOME/.glowup/init.zsh"
  else [[ -o interactive ]] && print -u2 "glowup: its shell setup is damaged and was skipped. Fix: glowup repair"
  fi
fi
# <<< glowup <<<
```

The shell setup is loaded only if it is there and zsh can parse it. If the file is damaged, your terminal still opens normally and prints one line telling you to run `glowup repair`.

Anything you already set up wins:

- An alias, function or command that already has one of glowup's names (`ll`, `..`, `show`) is left alone.
- If you use oh-my-zsh, powerlevel10k, starship or pure, or you set `PROMPT` or `RPROMPT` yourself, glowup keeps your prompt and does not print its welcome message. `GLOWUP_PROMPT=1` forces glowup's prompt.
- If you already had a `.zshrc`, glowup changes none of your shell options. On a brand-new setup it turns on `auto_cd`, `no_beep` and `interactive_comments`.
- If a marked glowup block is already in a file and holds lines of your own, glowup saves the whole file to `~/glowup-kept-files/` before replacing the block, and undo puts your lines back.

`~/glowup-kept-files/` is where anything of yours goes that undo cannot put back in place, for example a theme file glowup added and you then edited. glowup adds to that folder and never deletes from it. Most people never get one.

## The safety rules

1. **Proof of ownership.** The first file glowup writes into `~/.glowup` is a own list of everything it is about to add, with checksums. A `~/.glowup` folder without that file is never treated as glowup's, whatever is in it: glowup stops and tells you. Nothing is removed before you have confirmed.
2. **The undo record is checked, not trusted.** It is a file on disk, so it could be damaged or edited. Before using it, glowup checks that every entry is one of its few known targets (the list in [`src/glowup/targets.py`](src/glowup/targets.py)), really inside your home folder after following links, and of the right kind. One wrong entry and the whole record is refused with nothing changed. With `GLOWUP_HOME` set, glowup never runs `defaults` or any other command that acts on your real account, whatever the record says.
3. **Write-ahead undo record.** `~/.glowup/manifest.json` records each change, and what the result should be, *before* the change is made. A run that is stopped at any moment can still be undone.
4. **Backup first.** A file is copied into `~/.glowup/backups/` and its checksum recorded before glowup changes it.
5. **Files are edited in place and only appended to.** glowup adds its block to the end of the file that is already there. It does not write a copy and swap it in, so hard links, extended attributes, permissions and ownership stay as they were. Your own lines are never edited or reordered.
6. **Nothing is ever replaced, and no temporary files are left in your home.** New files are created only where nothing exists. glowup's only scratch space is inside `~/.glowup/`.
7. **No `sudo`.** Everything lives in your own home folder.
8. **No downloads, no remote scripts.** The font and the two zsh plugins ship inside the package. They were fetched once by `tools/vendor.py` from pinned releases with SHA-256 checks, and glowup verifies their checksums again on every run. glowup has no network code at all. No telemetry.
9. **Undo is exact, and checked.** Undo restores the original bytes, permissions and modified time, then looks at every file again. It prints "All undone" only if that check passed. If you edited a file after running glowup, undo removes only glowup's own lines, keeps yours, and says so. If you changed the lines between glowup's markers, undo leaves that file as it is and tells you.
10. **Nothing of yours is deleted.** A file glowup added that you later changed, a file you put into `~/.glowup`, or a saved original that could not go back in place is moved to `~/glowup-kept-files/` and listed.
11. **Interruptions roll back, and the message is checked.** Ctrl-C, closing the window, `kill` and a full disk all make glowup put back what it had done. It then looks at the disk. Only if nothing is left does it say so. Otherwise it lists what is still in place and tells you to run `glowup undo`. If the process is killed outright or the power goes, the next `glowup undo` finishes the job from the undo record.
12. **There is always a way out.** If the undo record is lost or refused, `glowup repair` cleans up from proof alone: blocks whose lines are exactly glowup's, files that glowup's own list says it created and that are unchanged, and the Terminal profile that list names. Anything it cannot prove is left where it is and listed.
13. **No write follows a link or leaves your home folder.** For every change, glowup opens the folder that contains the file one step at a time, refusing links, and checks it is inside your home folder. New files are created with a random temporary name and "must not exist yet", then renamed. A link planted where glowup wants to write is an error. A `.zshrc` that is a link to a file inside your home (a dotfiles folder) is supported, and glowup names the real file. One that points outside your home is refused.
14. **A file is deleted only with proof and matching content.** The undo record has a checksum seal over every field. The seal catches accidental damage and partial edits: a record that does not match its seal is set aside, and glowup uses the careful clean-up. Even with an intact record, undo deletes a file only if glowup's own list says glowup created it and its bytes are exactly what glowup wrote. The seal is not a defence against another program running as you. Its key is in `~/.glowup` next to the record, so a program that can rewrite both could forge a record. Such a program could also delete your files directly, so glowup does not pretend to stop it.
15. **Undo and repair always finish.** If a saved original is missing, glowup removes only its own marked lines from the file as it is now, keeps everything else, and says so. A restored file always keeps your read and write permission.

Honest limits:

- **The Apple Terminal step is the least tested part.** See the next section.
- **`glowup repair` is careful, not exact.** It only knows your earlier default Terminal profile if the backup survived. Otherwise it sets the default to "Basic" and tells you. A font that is identical to glowup's but that nothing proves glowup installed is left in place, so after a repair you may have to delete a font yourself in Font Book.
- **Opening a terminal can create ordinary shell files** such as `~/.zsh_history`. Those come from zsh, not from glowup, and undo does not remove them. glowup keeps its own cache inside `~/.glowup/`.

## The Apple Terminal step: what it does, and how to undo it by hand

This is the one place where glowup changes an app's own settings, and the one part that could not be tried for real during development (see "What has and has not been tested"). So here is exactly what happens.

- **When:** only if you run glowup from Apple's Terminal (`TERM_PROGRAM` is exactly `Apple_Terminal`). Run from iTerm2, Ghostty, kitty, Alacritty, VS Code, over ssh or anything else, glowup leaves Terminal's settings alone and says so.
- **Apply:** three `defaults write` commands on `com.apple.Terminal`. One adds a profile called "Glowup <theme>" to the profile list. Two set "Default Window Settings" and "Startup Window Settings" to that name. Your other profiles are not edited.
- **Undo:** the two settings go back to what they were, unless you changed them since. glowup's profile is removed as a single entry: `PlistBuddy -c 'Delete :"Window Settings":"Glowup <theme>"'` on Terminal's settings file. glowup then asks `defaults` whether the entry is gone. If it is not, glowup falls back to reading the profile list, removing its own profile and writing the list back with `defaults`. No other profile is edited by the first route. On a scratch settings file `defaults` saw the deletion at once, and PlistBuddy saved the file as XML where it had been binary (macOS reads both).
- **A very large profile list:** if the list is too large for the fallback route, apply leaves Terminal's settings alone and says so, so it never makes a change it could not take back.
- **Whether Terminal is open:** glowup checks with `pgrep -x Terminal`. If Terminal is open, it tells you to quit it (Cmd-Q) and open it again when the look has not changed, after apply and after undo, because Terminal keeps settings in memory and may write its own copy back when it quits. If Terminal is closed, the change is simply there the next time you open it. glowup also saves the profile as `~/.glowup/Glowup <theme>.terminal`, a file Terminal can import itself (`open` it, or double-click it).
- **Not yet known:** whether a Terminal that is already open shows the new profile on Cmd-N without being restarted, and whether it keeps it when you quit. If a new window still looks the old way, quit Terminal (Cmd-Q) and open it again.

To remove it by hand at any time, without glowup:

1. Open Terminal, then Terminal > Settings > Profiles.
2. Click the profile you want back (for example "Basic"), then click **Default** at the bottom of the list.
3. Click "Glowup <theme>" in the list and press the **−** button under the list.
4. In Settings > General, set "On startup, open" and "New windows open with" to the profile you want.

## Try it without touching your real setup

Point glowup at an empty folder and it treats that folder as your home. Nothing outside it is read or written.

```bash
mkdir /tmp/fake-home && GLOWUP_HOME=/tmp/fake-home glowup --theme tokyo --yes
```

```bash
GLOWUP_HOME=/tmp/fake-home glowup status
```

```bash
GLOWUP_HOME=/tmp/fake-home glowup undo
```

## How this differs from oh-my-zsh, starship and friends

Those tools are excellent, and glowup borrows from all of them. They are built for people who already live in a terminal. glowup is for the person opening one for the first time.

| | Decisions before it looks good | Install | Getting back to how it was |
|---|---|---|---|
| **[oh-my-zsh](https://github.com/ohmyzsh/ohmyzsh)** | A framework with hundreds of plugins and themes to choose from. Colours and font are still up to you. | Pipes a script from the internet into your shell. | `uninstall_oh_my_zsh` restores the `.zshrc` it saved at install time and sets your edits since then aside in a dated backup file. |
| **[starship](https://starship.rs)** | A prompt only. You install a Nerd Font, set it in your terminal, add a line to your shell config and edit a TOML file yourself. | A script piped into a shell, or Homebrew. | Manual: remove the line you added and delete the binary. |
| **[powerlevel10k](https://github.com/romkatv/powerlevel10k)** | A wizard with about a dozen questions. Prompt only. | Clone or plugin manager, plus a font you install. | Manual. |
| **[omakub](https://omakub.org)** | Zero decisions, which is the idea glowup likes most. It sets up a whole developer workstation, and it is for a fresh Ubuntu install only. | A script piped into a shell. | An uninstall menu for individual apps. It is meant for a fresh machine, not for trying and reverting. |
| **glowup** | None. Pick one of five looks, or press Enter. Theme, font, prompt, typing help, aliases and a welcome message all arrive together. | One `pipx` command. Nothing is downloaded when it runs. | `glowup undo`. Files are restored byte for byte, the result is checked, and the test suite stops the program at every write to prove it. |

The three differences, in short:

- **Zero decisions.** There is no config file and there are no plugins to choose. If you outgrow glowup, run `glowup undo` and move to one of the tools above. That is a good outcome.
- **Beginner focus.** The welcome message, the plain-English errors and the alias names assume you have never used a terminal.
- **Guaranteed undo.** It is the main feature, not an afterthought. The promise is tested against a fresh home, a customised `.zshrc`, a symlinked `.zshrc`, odd file encodings, existing Terminal, iTerm2 and Ghostty settings, theme switching, and failures half-way through.

## Why a built-in prompt and not starship

glowup's prompt is about 60 lines of zsh that ship inside the package. Starship would look just as good, and it would mean one of three things glowup refuses to do: download a binary when it runs, pipe an install script into a shell, or ask a beginner to install Homebrew first. A built-in prompt also keeps undo trivial (delete one folder), works offline, and has nothing to keep up to date. It uses zsh's own `vcs_info` for the git branch, so there is no extra program running.

One detail worth knowing: on a Mac without Apple's developer tools, the `git` command is a stub that pops up an install dialog. glowup's prompt checks for that and never calls it, so a beginner does not get a surprise dialog on every command.

## What has and has not been tested

- **287 automated tests**, all inside a temporary fake home.
- **Round trips:** apply then undo in eight starting states and all five themes. Afterwards every file's bytes, permissions and modified time match the starting state. Hard links and extended attributes on `.zshrc` are covered too.
- **Interruptions:** the program is stopped at every one of its write points (117 during apply, 59 during undo), once each with SIGKILL, SIGINT, SIGHUP and SIGTERM. After SIGKILL a following `glowup undo` must restore the home exactly. The other three must roll back, or for undo run to completion, on their own. Real signals sent from another process at scattered moments are tested as well.
- **Stuck states:** a missing, corrupt or truncated undo record, and a run killed in its very first steps.
- **Things glowup must refuse:** a `~/.glowup` folder without proof of ownership (five kinds), an undo record edited to point outside the home folder or at another app's settings (fourteen kinds), a state folder or backup swapped for a link, and targets reached through a link out of the home folder. Each test checks that nothing at all changed.
- **Things of yours it must keep:** lines inside a marked block, an edited Terminal profile, an edited theme file, your own files inside `~/.glowup`, a font you installed yourself, your prompt and your shell options.
- **A full disk** at 48 points during apply. The message must match what is really on disk, and undo must finish the job once there is space.
- **The shell setup** is loaded in a real `zsh` against the fake home, including with `setopt nounset` and `errexit`, and with no UTF-8 locale.
- **Real app settings:** the code path that uses the macOS `defaults` tool is exercised against scratch settings files only. The tests check that it writes nothing but glowup's three keys.
- **Python versions:** the suite passes on Python 3.12 and on 3.9, the version that ships with macOS.
- **Linux:** the suite passes in a Debian container, and a real run there (apply, status, a zsh session, undo) left the container's home folder identical. The shell setup, font and Ghostty are covered. Other Linux terminals are not themed yet. Adding one means adding one file in `src/glowup/terminals/`.
- **Not yet tested on a real Mac terminal.** By design, development never ran glowup against a real home folder or the real Terminal settings. The Terminal profile format was checked by decoding it with macOS's own libraries, but the first run on a real Terminal, iTerm2 or Ghostty window has not happened. That is why the first-run advice above is a dry run.

## Questions

**Will it break my existing setup?** It adds one block to the end of `.zshrc` and never edits your lines. Things you already have (aliases, prompt, plugins) win over glowup's.

**The icons show as boxes.** That terminal is not using the bundled font. Pick "JetBrainsMono Nerd Font" in its settings. In terminals glowup does not know, the prompt uses plain text with no icons.

**I use bash.** glowup styles zsh, the default shell on every Mac since 2019. The colours and font still apply. glowup never changes your shell.

**I deleted `~/.glowup` by hand.** Your shell still starts fine, because the line in `.zshrc` checks that the file exists. Run `glowup repair`: it removes the marked block if it is exactly glowup's, and a Terminal profile that is exactly the one glowup writes. It leaves the font files and theme files where they are, because with the folder gone nothing proves glowup installed them. It lists each one so you can delete it yourself.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]" && .venv/bin/python -m pytest
```

Every test runs inside a temporary fake home, with the real `HOME` swapped for an empty decoy folder that must still be empty when the test ends. The interruption tests in `tests/test_interruptions.py` take about a minute.

- `src/glowup/engine.py` is the safety core: undo record, backups, apply, undo, verification. `src/glowup/repair.py` is the clean-up for a lost record.
- `src/glowup/planner.py` builds the list of changes. `--dry-run` and the real run use the same list.
- `src/glowup/terminals/` has one small file per terminal app.
- `src/glowup/assets/zsh/init.zsh` is the whole shell setup.
- `tools/vendor.py` re-fetches the bundled font and plugins from pinned releases. `tools/render_previews.py` redraws the pictures and `tools/render_demo.py` redraws the demo GIF.

## Credits and licence

MIT, see [LICENSE](LICENSE). Bundled font, plugins and colour palettes are credited in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md): JetBrainsMono Nerd Font (OFL 1.1), zsh-autosuggestions (MIT), zsh-syntax-highlighting (BSD 3-Clause), and the Tokyo Night, Catppuccin, Dracula, Gruvbox and Rosé Pine colour schemes.
