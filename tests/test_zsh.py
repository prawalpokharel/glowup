"""Run the real zsh against a fake home to check the shell setup loads cleanly."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import glowup
from conftest import make_custom_zshrc, snapshot
from glowup.engine import Engine
from glowup.planner import build_plan
from glowup.themes import THEMES

ZSH = shutil.which("zsh")
pytestmark = pytest.mark.skipif(ZSH is None, reason="zsh is not installed")
# A UTF-8 locale that exists on a stock machine of each kind.
UTF8_LOCALE = "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"
INIT = Path(glowup.__file__).parent / "assets" / "zsh" / "init.zsh"


def zsh(home: Path, script: str, term_program: str = "ghostty", extra_env=None):
    env = {
        "HOME": str(home),
        "PATH": "/usr/bin:/bin",
        "TERM": "xterm-256color",
        "TERM_PROGRAM": term_program,
        "LANG": UTF8_LOCALE,
    }
    env.update(extra_env or {})
    return subprocess.run(
        [ZSH, "-i", "-c", script], env=env, cwd=str(home), capture_output=True, text=True, timeout=60
    )


def test_init_file_has_no_syntax_errors():
    done = subprocess.run([ZSH, "-n", str(INIT)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_fresh_shell_gets_prompt_plugins_aliases_and_banner(home, env):
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    done = zsh(
        home,
        'print "hl=${+functions[_zsh_highlight]} as=${+functions[_zsh_autosuggest_start]}";'
        'print -r -- "prompt=$PROMPT"; alias ll; alias ..; alias show; print "icons=$_glowup_icons"',
    )
    assert done.returncode == 0
    assert done.stderr == ""
    assert "hl=1 as=1" in done.stdout
    assert "_glowup_arrow" in done.stdout
    assert "ll='ls -lh'" in done.stdout
    assert "icons=1" in done.stdout
    assert "Five commands to try" in done.stdout
    assert done.stdout.count("    ") >= 5
    # Nothing may appear in the home folder itself just from opening a shell.
    assert not (home / ".zcompdump").exists()


def test_plain_text_fallback_outside_supported_terminals(home, env):
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    done = zsh(home, 'print "icons=$_glowup_icons arrow=$_glowup_arrow"', term_program="vscode")
    assert "icons=0 arrow=>" in done.stdout and done.stderr == ""


def test_no_utf8_locale_still_loads_everything(home, env):
    """Without LANG, icon characters cannot be printed. Nothing else may break."""
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    done = zsh(
        home,
        'print "hl=${+functions[_zsh_highlight]} as=${+functions[_zsh_autosuggest_start]} icons=$_glowup_icons";'
        '_glowup_precmd; print -P -- "$PROMPT"',
        extra_env={"LANG": "", "LC_ALL": "C"},
    )
    assert done.stderr == ""
    assert "hl=1 as=1 icons=0" in done.stdout
    assert "Five commands to try" in done.stdout


def test_existing_aliases_and_prompt_frameworks_win(home, env):
    make_custom_zshrc(home)
    with open(home / ".zshrc", "ab") as handle:
        handle.write(b"ZSH=$HOME/.oh-my-zsh\nPROMPT='mine> '\n")
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    done = zsh(home, 'alias ll; alias gs; print -r -- "prompt=[$PROMPT]"; whence -w mkcd')
    assert "ll='ls -la --mine'" in done.stdout
    assert "gs='git status'" in done.stdout
    assert "prompt=[mine> ]" in done.stdout
    assert "mkcd: function" in done.stdout


def test_banner_can_be_switched_off(home, env):
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    zsh(home, "starter off")
    assert "Five commands" not in zsh(home, "true").stdout
    zsh(home, "starter on")
    assert "Five commands" in zsh(home, "true").stdout
    assert "Five commands" not in zsh(home, "true", extra_env={"GLOWUP_BANNER": "0"}).stdout


def test_unknown_command_gets_a_plain_english_message(home, env):
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    done = zsh(home, "definitely-not-a-command-xyz; print rc=$?")
    assert "is not a command this computer knows" in done.stderr
    assert "rc=127" in done.stdout


def test_prompt_shows_git_branch(home, env):
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    repo = home / "proj"
    repo.mkdir()
    genv = dict(os.environ, HOME=str(home), GIT_CONFIG_NOSYSTEM="1")
    subprocess.run([git, "init", "-q", "-b", "feature%x", str(repo)], check=True, env=genv)
    done = zsh(home, "cd proj; _glowup_precmd; print -P -- \"$_glowup_branch\"",
               extra_env={"PATH": os.path.dirname(git) + ":/usr/bin:/bin"})
    assert "feature%x" in done.stdout, done.stdout + done.stderr


def test_undo_after_real_shell_use_is_still_byte_identical(home, env):
    make_custom_zshrc(home)
    before = snapshot(home)
    Engine(env).apply(build_plan(env, THEMES["dawn"]))
    zsh(home, "ll >/dev/null; starter off")       # creates the completion cache and a quiet flag
    assert (home / ".glowup" / "quiet").exists()
    assert Engine(env).undo().exact
    assert snapshot(home) == before


def test_shell_survives_glowup_folder_being_deleted_by_hand(home, env):
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    shutil.rmtree(home / ".glowup")
    done = zsh(home, "print still-works")
    assert done.returncode == 0 and "still-works" in done.stdout and done.stderr == ""


@pytest.mark.parametrize("option", ["nounset", "errexit", "nounset errexit"])
def test_strict_shell_options_cause_no_errors(home, env, option):
    """A user's `setopt nounset` must not make every shell print errors."""
    (home / ".zshrc").write_text(f"setopt {option}\n")
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    script = (
        'print "hl=${+functions[_zsh_highlight]} as=${+functions[_zsh_autosuggest_start]}";'
        '[[ -o nounset ]] && print nounset-still-on; [[ -o errexit ]] && print errexit-still-on;'
        "_glowup_preexec; _glowup_precmd; starter >/dev/null; print finished"
    )
    for term_program in ("ghostty", ""):
        done = zsh(home, script, term_program=term_program)
        assert done.stderr == "", done.stderr
        assert "hl=1 as=1" in done.stdout and "finished" in done.stdout
        for name in option.split():
            assert f"{name}-still-on" in done.stdout     # the user's option is put back


def test_unset_term_program_is_fine_under_nounset(home, env):
    (home / ".zshrc").write_text("setopt nounset\n")
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    done = subprocess.run(
        [ZSH, "-i", "-c", "print loaded=$GLOWUP_LOADED"],
        env={"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "xterm-256color"},
        cwd=str(home), capture_output=True, text=True, timeout=60,
    )
    assert done.stderr == "" and "loaded=1" in done.stdout


def test_first_prompt_is_not_red(home, env):
    """Loading glowup must leave a zero exit status behind."""
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    done = subprocess.run(
        [ZSH, "-i", "-c", 'source ~/.glowup/init.zsh; print "rc=$?"; unset GLOWUP_LOADED; source ~/.glowup/init.zsh >/dev/null; print "rc2=$?"'],
        env={"HOME": str(home), "PATH": "/usr/bin:/bin", "TERM": "xterm-256color", "GLOWUP_BANNER": "0"},
        cwd=str(home), capture_output=True, text=True, timeout=60,
    )
    assert "rc=0" in done.stdout and "rc2=0" in done.stdout, done.stdout + done.stderr


def test_glowup_command_works_from_the_new_prompt_when_not_on_path(home, env):
    """`glowup undo` is what the banner tells people to type, so it has to exist."""
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    launcher = home / ".glowup" / "launcher"
    assert os.access(launcher, os.X_OK)
    assert sys.executable in launcher.read_text()
    done = zsh(home, "whence -w glowup")
    assert "glowup: function" in done.stdout


# ---- your prompt and your options win -------------------

OPTIONS = 'print "autocd=$options[autocd] beep=$options[beep] comments=$options[interactivecomments]"'


def test_a_prompt_you_set_by_hand_is_kept(home, env):
    (home / ".zshrc").write_text("PROMPT='mine> '\nRPROMPT='%T'\n")
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    done = zsh(home, 'print -r -- "prompt=[$PROMPT] right=[$RPROMPT]"; ' + OPTIONS)
    assert done.stderr == ""
    assert "prompt=[mine> ] right=[%T]" in done.stdout
    # An existing .zshrc: the shell options stay exactly as zsh had them.
    assert "autocd=off beep=on comments=off" in done.stdout
    assert "Five commands to try" not in done.stdout
    assert "hl=" not in done.stdout and zsh(home, "alias ll").stdout.strip() == "ll='ls -lh'"


@pytest.mark.parametrize(
    "framework",
    ["p10k() { : }", "ZSH_THEME=robbyrussell", "starship_precmd() { : }", "POWERLEVEL9K_MODE=nerdfont-complete"],
)
def test_prompt_frameworks_keep_their_prompt_and_get_no_banner(home, env, framework):
    (home / ".zshrc").write_text(framework + "\nPROMPT='theirs %# '\n")
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    done = zsh(home, 'print -r -- "prompt=[$PROMPT]"; print "as=${+functions[_zsh_autosuggest_start]}"')
    assert done.stderr == ""
    assert "prompt=[theirs %# ]" in done.stdout and "as=1" in done.stdout
    assert "Five commands to try" not in done.stdout      # p10k's instant prompt objects to output


def test_friendlier_options_only_on_a_brand_new_shell_setup(home, env):
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    assert (home / ".glowup" / "fresh").exists()
    done = zsh(home, OPTIONS)
    assert "autocd=on beep=off comments=on" in done.stdout
    assert "Five commands to try" in done.stdout


def test_the_plan_says_when_your_prompt_is_kept(home, env):
    (home / ".zshrc").write_text('eval "$(starship init zsh)"\n')
    notes = " ".join(build_plan(env, THEMES["tokyo"]).notes)
    assert "starship" in notes and "prompt is kept" in notes and "shell options" in notes


# ---- strict options and a damaged setup file -------------------------------------------------------------


def test_ksh_arrays_with_nounset_loads_no_per_keystroke_plugins(home, env):
    (home / ".zshrc").write_text("setopt nounset ksh_arrays\n")
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    done = zsh(
        home,
        'print "hl=${+functions[_zsh_highlight]} as=${+functions[_zsh_autosuggest_start]}"; alias ll',
    )
    assert done.returncode == 0 and done.stderr == ""
    assert "hl=0 as=0" in done.stdout and "ll='ls -lh'" in done.stdout


@pytest.mark.parametrize("keep", [0, 300, 1500, 4000])
def test_a_damaged_shell_setup_never_breaks_opening_a_terminal(home, env, keep):
    make_custom_zshrc(home)
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    init = home / ".glowup" / "init.zsh"
    init.write_bytes(init.read_bytes()[:keep])       # cut off, as after a disk fault
    done = zsh(home, "alias gs; print still-works")
    assert done.returncode == 0
    assert "parse error" not in done.stderr and "still-works" in done.stdout
    assert "gs='git status'" in done.stdout


def test_starter_off_does_not_write_through_a_planted_link(home, env, tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("precious\n")
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    os.symlink(str(victim), home / ".glowup" / "quiet")
    zsh(home, "starter off")
    assert victim.read_text() == "precious\n"
    quiet = home / ".glowup" / "quiet"
    assert quiet.exists() and not quiet.is_symlink()


def test_a_setup_file_cut_short_at_any_byte_runs_nothing(tmp_path):
    """Every byte position. A cut copy either does not parse (so the line in
    ~/.zshrc skips it) or it ends before the first command (comments only)."""
    whole = INIT.read_bytes()
    first_command = whole.index(b"\n{\n") + 1
    from concurrent.futures import ThreadPoolExecutor

    def accepted_by_mistake(keep):
        scratch = tmp_path / f"cut-{keep}.zsh"
        scratch.write_bytes(whole[:keep])
        parses = subprocess.run([ZSH, "-n", str(scratch)], capture_output=True).returncode == 0
        scratch.unlink()
        return parses and keep > first_command and whole[keep:].strip() != b""

    with ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as pool:
        wrongly_accepted = [keep for keep, bad in enumerate(pool.map(accepted_by_mistake, range(len(whole)))) if bad]
    assert not wrongly_accepted, wrongly_accepted[:20]


@pytest.mark.parametrize("fraction", [0.02, 0.1, 0.3, 0.5, 0.7, 0.9, 0.999])
def test_a_damaged_setup_file_costs_one_line_of_advice(home, env, fraction):
    make_custom_zshrc(home)
    Engine(env).apply(build_plan(env, THEMES["tokyo"]))
    init = home / ".glowup" / "init.zsh"
    whole = init.read_bytes()
    os.chmod(init, 0o600)
    init.write_bytes(whole[: int(len(whole) * fraction)])
    done = zsh(home, "alias gs >/dev/null && print still-works")
    hint = "glowup: its shell setup is damaged and was skipped. Fix: glowup repair\n"
    assert done.returncode == 0 and "still-works" in done.stdout
    assert done.stderr in ("", hint), done.stderr
    if int(len(whole) * fraction) > whole.index(b"\n{\n") + 2:
        assert done.stderr == hint
