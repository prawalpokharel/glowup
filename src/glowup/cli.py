"""The `glowup` command."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .engine import KEPT_DIR, AppendBlock, Engine, Plan, SetPrefs, UndoReport, WriteFile, install_signal_handlers
from .env import Env
from .errors import GlowupError
from .fsutil import read_bytes, sha256
from .planner import build_plan
from .repair import repair
from .prefs import decode_value, get_key, terminal_running
from .targets import TERMINAL_DOMAIN
from .themes import DEFAULT_THEME, THEMES, Theme, find_theme
from .ui import Printer

EPILOG = """\
examples:
  glowup                  pick a look, see exactly what will change, then confirm
  glowup --theme tokyo    skip the picker
  glowup --dry-run        show every planned change and stop
  glowup status           what is set up right now
  glowup undo             put everything back exactly as it was
  glowup repair           clean up when the undo record is lost or cannot be trusted

themes: {themes}
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="glowup",
        description="Make your terminal look good and feel friendlier, in one command. Fully undoable.",
        epilog=EPILOG.format(themes=", ".join(THEMES)),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "command",
        nargs="?",
        default="apply",
        choices=["apply", "undo", "status", "themes", "repair"],
        help="what to do (default: apply)",
    )
    parser.add_argument("--theme", "-t", metavar="NAME", help="which look to use: " + ", ".join(THEMES))
    parser.add_argument("--dry-run", "-n", action="store_true", help="print every planned change, change nothing")
    parser.add_argument("--yes", "-y", action="store_true", help="do not ask for confirmation")
    parser.add_argument("--version", action="version", version=f"glowup {__version__}")
    return parser


# ---- printing a plan -----------------------------------------------------------


def _exists(path: Path, ours: set) -> bool:
    return (path.exists() or path.is_symlink()) and str(path) not in ours


def print_plan(p: Printer, env: Env, plan: Plan, theme: Theme, verbose: bool, ours: set) -> None:
    p.out(p.bold("Here is everything glowup will do ") + p.dim(f"(theme: {theme.title})"))
    p.out()
    number = 0
    for change in plan.changes:
        number += 1
        p.out(f"  {number:>2}. {p.bold((change.group + ':').ljust(10))} {change.summary}")
        p.out(f"      {p.dim(env.pretty(change.path))}")
        if not verbose:
            continue
        if isinstance(change, WriteFile):
            p.out(p.dim(f"      {len(change.data):,} bytes, new file, sha256 {sha256(change.data)[:16]}..."))
        elif isinstance(change, AppendBlock):
            for line in change.block.rstrip("\n").split("\n"):
                p.out("      " + p.green("+ " + line))
        elif isinstance(change, SetPrefs):
            p.out(p.dim(f"      settings domain {change.domain}"))
            for keypath, value in change.edits:
                shown = f' = "{value}"' if isinstance(value, str) else f"  ({len(value)} settings: colours, font, window size)"
                p.out("      " + p.green("+ " + " > ".join(keypath) + shown))
    number += 1
    p.out(f"  {number:>2}. {p.bold('Glowup:'.ljust(10))} create its own folder (prompt, plugins, your backups, the undo record)")
    p.out(f"      {p.dim(env.pretty(env.state_dir))}")
    if verbose:
        for rel in sorted(plan.state_files):
            p.out(p.dim(f"      {rel}  ({len(plan.state_files[rel]):,} bytes)"))
        p.out(p.dim("      manifest.json and backups/ (written as changes are made)"))
    if plan.notes:
        p.out()
        for note in plan.notes:
            p.out("  " + p.yellow("Note: ") + note)
    p.out()
    p.out(p.dim("  No sudo. No downloads. Nothing outside this list is touched."))
    p.out(p.dim("  Every changed file is backed up first. Undo any time with: ") + p.bold("glowup undo"))


def pick_theme(p: Printer) -> Theme:
    p.out(p.bold("Pick a look") + p.dim("  (you can switch later by running glowup again)"))
    p.out()
    keys = list(THEMES)
    for index, key in enumerate(keys, start=1):
        theme = THEMES[key]
        p.out(f"  {p.bold(str(index))}  {p.bold(theme.key.ljust(12))} {theme.title}: {theme.tagline}")
        for line in p.swatch(theme):
            p.out("     " + line)
        p.out()
    for _attempt in range(3):
        try:
            answer = input(f"Type a number 1-{len(keys)}, or press Enter for {DEFAULT_THEME}: ").strip()
        except EOFError:
            raise GlowupError("No theme was picked, so nothing was changed.")
        if not answer:
            return THEMES[DEFAULT_THEME]
        try:
            return find_theme(answer)
        except GlowupError:
            p.out(f"  That is not one of the choices. Try a number from 1 to {len(keys)}.")
    raise GlowupError("No theme was picked, so nothing was changed.")


def confirm(question: str) -> bool:
    try:
        answer = input(question).strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


# ---- commands ------------------------------------------------------------------


def _clean_up_earlier_run(engine: Engine, env: Env, p: Printer, kind: str) -> None:
    """Deal with what an earlier run left behind. Only called after the user said yes."""
    if kind in ("orphan", "invalid"):
        p.out("Cleaning up the earlier run first.")
        report = repair(env)
    else:
        p.out("Putting the current setup back first.")
        report = engine.undo()
    print_undo(p, report.lines)
    p.out()
    if not report.ok:
        raise GlowupError(
            "The earlier setup could not be fully put back, so the new look was not applied.",
            "See the lines marked !! above, then run `glowup undo` again.",
        )


def cmd_apply(args: argparse.Namespace, env: Env, p: Printer) -> int:
    engine = Engine(env)
    kind, previous = engine.inspect()
    if kind == "foreign":
        raise engine.refusal(kind)
    interactive = sys.stdin.isatty() and not args.yes

    if args.theme:
        theme = find_theme(args.theme)
    elif interactive and not args.dry_run:
        theme = pick_theme(p)
        p.out()
    else:
        theme = THEMES[DEFAULT_THEME]

    # Nothing below changes or deletes anything until the user has confirmed.
    ours = set()
    if kind == "ok":
        ours = {str(engine._abs(c["path"])) for c in previous.get("changes", []) if not c.get("existed")}
        if previous.get("theme") == theme.key and previous.get("complete") and not args.dry_run:
            p.out(f"You already have the {theme.title} glowup. Nothing to do.")
            p.out(p.dim("Try another look with `glowup --theme NAME`, or remove it with `glowup undo`."))
            return 0
        if previous.get("complete"):
            old = THEMES.get(previous.get("theme", ""))
            p.out(
                f"glowup is already set up{' with ' + old.title if old else ''}. "
                "To switch, it first undoes that setup, then applies the new one."
            )
        else:
            p.out("An earlier glowup run was cut off. It will be put back first, then the new look is applied.")
        p.out()
    elif kind in ("orphan", "invalid"):
        marker = engine.marker or {}
        ours = {str(engine._abs(stored)) for stored in list(marker.get("creates", {})) + list(marker.get("new_files", {}))}
        p.out(
            "An earlier glowup run was cut off and its undo record cannot be used. glowup will first remove "
            "what that run provably added (the same as `glowup repair`), then apply the new look."
        )
        p.out()

    plan = build_plan(env, theme, ours, switching=kind in ("ok", "orphan", "invalid"))
    if env.sandbox:
        p.out(p.yellow("Sandbox: ") + f"GLOWUP_HOME is set, so only {env.home} is touched.")
        p.out()
    print_plan(p, env, plan, theme, verbose=args.dry_run, ours=ours)
    p.out()

    if args.dry_run:
        p.out(p.bold("Dry run: nothing was changed."))
        return 0

    if not args.yes:
        if not sys.stdin.isatty():
            raise GlowupError(
                "glowup needs you to confirm, but there is no keyboard attached to this run.",
                "Nothing was changed. Run it in a terminal window, or add --yes to skip the question.",
            )
        if not confirm("Go ahead? [y/N] "):
            p.out("Okay. Nothing was changed.")
            return 0

    if kind in ("ok", "orphan", "invalid"):
        _clean_up_earlier_run(engine, env, p, kind)
        plan = build_plan(env, theme, set())

    engine = Engine(env)
    engine.apply(plan)

    p.out()
    p.out(p.green("Done.") + f" Your terminal now has the {p.bold(theme.title)} look.")
    p.out()
    for notice in engine.notices:
        p.out("  " + p.yellow("Note: ") + notice)
    for step in plan.next_steps:
        p.out("  " + step)
    if not plan.next_steps:
        p.out("  Open a new terminal window to see it.")
    p.out()
    p.out("  Changed your mind? " + p.bold("glowup undo") + " puts everything back exactly as it was.")
    return 0


def print_undo(p: Printer, lines: Sequence[Any]) -> None:
    for line in lines:
        mark = p.green("ok") if line.ok else p.red("!!")
        p.out(f"  {mark}  {line.path}: {line.outcome}")


def _finish_undo(p: Printer, env: Env, report: UndoReport, repaired: bool) -> int:
    """Say what happened. "All undone" is only printed after the result was checked."""
    print_undo(p, report.lines)
    p.out()
    if not report.ok:
        p.out(p.red("Not everything could be put back.") + " The lines marked !! above say what and why.")
        if (env.state_dir / "backups").is_dir():
            p.out("Your saved originals are still in " + env.pretty(env.state_dir / "backups") + ".")
        p.out("After fixing the cause, run `glowup undo` again.")
        return 1
    kept = env.home / KEPT_DIR
    if repaired:
        p.out(p.green("Cleaned up.") + " Everything that is provably glowup's is gone. The lines above say what was left alone.")
        p.out("Because the undo record could not be used, this was a careful clean-up, not an exact restore.")
    elif report.exact:
        p.out(p.green("All undone.") + " Every file was checked and is back exactly as it was.")
    else:
        p.out(p.green("Undone.") + " glowup's changes were removed and that was checked. The lines above say what of yours was kept.")
    if kept.is_dir() and not (repaired is False and report.exact):
        p.out(f"Anything of yours that could not go back in place is in {env.pretty(kept)}. glowup never deletes that folder.")
    p.out("Open a new terminal window to see it.")
    if env.platform == "darwin" and any(TERMINAL_DOMAIN in line.path for line in report.lines):
        running = None if env.sandbox else terminal_running()
        if running is False:
            p.out("Terminal is not open, so its settings are final: the glowup profile is gone.")
        else:
            p.out(
                ("Terminal is open. It" if running else "If Terminal is open, it")
                + " keeps its settings in memory and may write them back when it quits. Quit Terminal "
                "(Cmd-Q) and open it again. If Settings > Profiles then still lists the glowup profile, "
                "select it and press the minus button."
            )
    return 0


def cmd_undo(args: argparse.Namespace, env: Env, p: Printer) -> int:
    engine = Engine(env)
    kind, manifest = engine.inspect()
    if kind == "none":
        p.out("Nothing to undo: glowup is not set up here.")
        return 0
    if kind == "foreign":
        raise engine.refusal(kind)
    if kind == "empty":
        if not args.dry_run:
            engine.undo()
        p.out("Nothing to undo: glowup is not set up here.")
        return 0
    if kind in ("orphan", "invalid"):
        why = "is missing or unreadable" if kind == "orphan" else f"is not as glowup wrote it ({engine.reason})"
        if args.dry_run:
            p.out(f"The undo record {why}. `glowup undo` would remove what is provably")
            p.out("glowup's: its exact lines, the files its own list says it added, and its profile")
            p.out("(the same as `glowup repair`).")
            p.out()
            p.out(p.bold("Dry run: nothing was changed."))
            return 0
        p.out(f"The undo record {why}, so glowup is not using it.")
        p.out("It is removing only what is provably its own: its exact lines, the files its own list")
        p.out("says it added (if they are unchanged), and its profile. Nothing of yours is deleted.")
        p.out()
        return _finish_undo(p, env, repair(env), repaired=True)
    if args.dry_run:
        p.out(p.bold("glowup undo would put these back:"))
        p.out()
        for entry in reversed(manifest.get("changes", [])):
            what = "restore the original" if entry.get("existed") else "remove"
            if entry["kind"] == "prefs" and entry.get("backend") == "defaults":
                what = "remove glowup's profile and restore your previous default"
            p.out(f"  {env.pretty(engine._abs(entry['path']))}: {what}")
        p.out(f"  {env.pretty(env.state_dir)}: remove")
        p.out()
        p.out(p.bold("Dry run: nothing was changed."))
        return 0
    return _finish_undo(p, env, engine.undo(), repaired=False)


def cmd_repair(args: argparse.Namespace, env: Env, p: Printer) -> int:
    engine = Engine(env)
    kind, _ = engine.inspect()
    if kind == "foreign":
        raise engine.refusal(kind)
    if kind == "ok" and not args.dry_run:
        p.out("The undo record is intact, so this runs a normal undo, which restores everything exactly.")
        p.out()
        return _finish_undo(p, env, engine.undo(), repaired=False)
    if args.dry_run:
        p.out("`glowup repair` would remove what is provably glowup's: its exact lines, the files its")
        p.out("own list says it added, and its profile. Anything else is left alone and listed.")
        p.out(p.bold("Dry run: nothing was changed."))
        return 0
    p.out("Looking for what is provably glowup's.")
    p.out()
    report = repair(env)
    if not report.lines:
        p.out("Nothing of glowup's was found. Your setup is clean.")
        return 0
    return _finish_undo(p, env, report, repaired=True)


def _check(engine: Engine, entry: Dict[str, Any]) -> str:
    """Is this change still in place? Returns '' when it is, else a short reason."""
    path = engine._abs(entry["path"])
    if entry["kind"] == "prefs" and engine.prefs_backend == "defaults":
        data = engine._prefs(entry).read()
        for edit in entry.get("edits", []):
            if get_key(data, edit["keypath"]) != decode_value(edit["new"]):
                return "you changed this setting since"
        return ""
    current = read_bytes(path)
    if current is None:
        return "the file is gone"
    if entry["kind"] == "block":
        block = entry.get("block") or ""
        text = current.decode("utf-8", "surrogateescape")
        return "" if block and block in text else "glowup's lines are no longer in it, or were changed"
    if sha256(current) != entry.get("sha_after"):
        return "changed since glowup wrote it"
    return ""


def cmd_status(args: argparse.Namespace, env: Env, p: Printer) -> int:
    engine = Engine(env)
    kind, manifest = engine.inspect()
    if kind in ("none", "empty"):
        p.out("glowup is not set up here. Your terminal is as you left it.")
        p.out(p.dim("Run `glowup` to start, or `glowup --dry-run` to see what it would do."))
        return 0
    if kind == "foreign":
        p.out(f"glowup is not set up here, but a folder called {env.pretty(env.state_dir)} exists")
        p.out(f"and {engine.reason}. glowup will not touch it.")
        return 0
    if kind == "invalid":
        p.out(p.yellow(f"The undo record is not as glowup wrote it ({engine.reason}), so glowup will not use it."))
        p.out("Some of glowup's changes may still be in place.")
        p.out("Clean up with: " + p.bold("glowup repair") + " (it removes only what is provably glowup's)")
        return 1
    if kind == "orphan":
        p.out(p.yellow("A glowup run was cut off and its undo record is missing or unreadable."))
        p.out("Some of glowup's changes may still be in place.")
        p.out("Clean up with: " + p.bold("glowup repair"))
        return 1
    theme = THEMES.get(manifest.get("theme", ""))
    title = theme.title if theme else str(manifest.get("theme", "unknown"))
    p.out(p.bold(f"glowup is set up: {title}") + p.dim(f"   (since {manifest.get('applied_at', '?')})"))
    if not manifest.get("complete"):
        p.out(p.yellow("The last run did not finish. Run `glowup undo` to put everything back."))
    p.out()
    for entry in manifest.get("changes", []):
        if entry.get("undone"):
            continue
        problem = _check(engine, entry)
        mark = p.green("ok") if not problem else p.yellow("~ ")
        kept = "backup kept" if entry.get("backup") else ("added by glowup" if not entry.get("existed") else "previous values recorded")
        line = f"  {mark}  {env.pretty(engine._abs(entry['path']))}"
        p.out(line + p.dim(f"   {entry.get('group', '')}: {kept}") + (p.yellow(f"   ({problem})") if problem else ""))
    p.out(f"  {p.green('ok')}  {env.pretty(env.state_dir)}" + p.dim("   prompt, plugins, backups, undo record"))
    p.out()
    p.out("Put everything back with: " + p.bold("glowup undo"))
    return 0


def cmd_themes(args: argparse.Namespace, env: Env, p: Printer) -> int:
    for theme in THEMES.values():
        p.out(f"  {p.bold(theme.key.ljust(12))} {theme.title}: {theme.tagline}")
        for line in p.swatch(theme):
            p.out("     " + line)
        if p.colour:
            p.out()
    p.out(p.dim("Use one with: glowup --theme NAME"))
    return 0


def _aftermath(env: Optional[Env]) -> str:
    """After a run was stopped: look at the disk, then say what is true."""
    if env is None:
        return "Nothing was changed."
    try:
        kind, manifest = Engine(env).inspect()
    except Exception:
        kind, manifest = "unknown", None
    if kind == "none":
        return "Nothing of glowup's is in place: anything it had started was put back."
    if kind == "ok" and manifest.get("complete"):
        return "Your glowup setup is still in place and unchanged. Run `glowup status` to see it."
    if kind == "foreign":
        return "Nothing was changed."
    return "Some of glowup's changes are still in place. Run `glowup undo` to put everything back."


COMMANDS = {"apply": cmd_apply, "undo": cmd_undo, "status": cmd_status, "themes": cmd_themes, "repair": cmd_repair}


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    p = Printer()
    install_signal_handlers()  # a closed window or `kill` rolls back like Ctrl-C
    env = None
    try:
        env = Env.from_environment()
        return COMMANDS[args.command](args, env, p)
    except GlowupError as exc:
        err = Printer(sys.stderr)
        err.out(err.red("glowup: ") + exc.message)
        if exc.hint:
            err.out("        " + exc.hint)
        return 1
    except KeyboardInterrupt:
        err = Printer(sys.stderr)
        err.out()
        err.out("Stopped. " + _aftermath(env))
        return 130
    except Exception as exc:  # a bug: stay calm and stay honest
        if os.environ.get("GLOWUP_DEBUG"):
            raise
        err = Printer(sys.stderr)
        err.out(err.red("glowup: ") + f"something unexpected went wrong ({type(exc).__name__}: {exc}).")
        err.out("        " + _aftermath(env))
        err.out("        To see the technical details, run it again with GLOWUP_DEBUG=1 in front.")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
