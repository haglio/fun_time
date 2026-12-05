from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import re
import shlex
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

from app_support.dependencies import pinned_siblings
from app_support.siblings import RENAMED_SIBLINGS, primary_checkout_of
from app_support.subprocess_utils import hidden_subprocess_kwargs
from app_support.win32 import Shortcut, TaskbarApp, describe_taskbar_app, write_shortcut

from . import config as config_module
from . import preview_marker
from .branch_seeding import (
    mirror_private_overlays,
    seed_what_is_costly_to_rebuild,
)
from .checkout_overrides import ORIGENERATOR_DIR_OVERRIDE_NAME
from .child_launch import no_console_window
from .config import (
    DEFAULT_CONFIG_PATH,
    SIBLING_CHECKOUTS_KEY,
    SIBLING_CHECKOUTS_KEY_BEFORE_THE_RENAME,
    ProjectConfig,
    load_config,
)
from .process_identity import NAMER
from .project_paths import (
    PROJECT_ICON,
    SIBLING_CHECKOUTS_OVERRIDE_NAME,
    STATE_DIRNAME,
    override_lines,
    sibling_checkouts_named_in,
)
from .shortcuts import read_shortcuts

# Written into the worktree's own state dir, which is git-ignored — this file
# holds the machine's real library paths and must never be committable.
BRANCH_CONFIG_NAME = "fun_time_branch_config.json"

OUT_OF_DATE_NOTE_NAME = "branch_out_of_date.txt"

LAUNCHER_NAME = "launch_branch.vbs"

# Each generated launcher is "Verify <branch>.lnk", written in the worktree it
# runs.  ``*.lnk`` is git-ignored, which is what makes a checkout a safe place
# to leave one.
SHORTCUT_PREFIX = "Verify "
SHORTCUT_SUFFIX = ".lnk"

SHORTCUT_VR_INFIX = " in VR"
VR_LAUNCH_FLAG = "--vr"
VR_ICON_NAME = "vr_icon.ico"
DESKTOP_ICON_NAME = "icon.ico"

RESERVED_IN_FILENAMES = r'[<>:"/\|?*]'

DETACHED = "(detached)"

_SUPERSEDED_PATH_KEYS = ("portrait_dir", "landscape_dir", "genau_dir", "genau_python_exe",
                         "genau_config_path")


def _git(args: list[str], cwd: Path, *, stdin: str | None = None) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
        encoding="utf-8",
        errors="replace",
        **hidden_subprocess_kwargs(),
    )
    return result.stdout


def _the_checkout_fun_time_was_imported_from() -> Path:
    return config_module.PROJECT_DIR


def primary_checkout() -> Path:
    return primary_checkout_of(_the_checkout_fun_time_was_imported_from())


def _paths_a_branch_would_read_against_its_worktree(real: ProjectConfig) -> dict[str, dict[str, object]]:
    paths, regen = real.paths, real.regen
    return {
        "paths": {
            "ahk_exe": paths.ahk_exe,
            "python_exe": paths.python_exe,
            "main_player_library_dirs": paths.main_funestra_library_dirs,
            SIBLING_CHECKOUTS_KEY: paths.sibling_checkouts,
            "broker_tray_launcher": paths.broker_tray_launcher,
            "origenerator_dir": paths.origenerator_dir,
            "origenerator_python_exe": paths.origenerator_python_exe,
        },
        "regen": {
            "media_root": regen.media_root,
            "metadata_root": regen.metadata_root,
        },
        "vr": {
            "library_dirs": real.vr.library_dirs,
        },
    }


def _pin_paths_to_the_primary(raw: dict, real: ProjectConfig) -> None:
    for section, values in _paths_a_branch_would_read_against_its_worktree(real).items():
        for key, value in values.items():
            if value is None:
                raw.get(section, {}).pop(key, None)
            elif isinstance(value, tuple):
                raw.setdefault(section, {})[key] = [str(item) for item in value]
            else:
                raw.setdefault(section, {})[key] = str(value)
    for key in _SUPERSEDED_PATH_KEYS:
        raw.get("paths", {}).pop(key, None)


def _give_the_branch_its_own_state(raw: dict, state_dir: Path) -> None:
    raw["paths"]["state_dir"] = str(state_dir)


def _the_machines_one_broker_keeps_its_files(raw: dict, real: ProjectConfig) -> None:
    raw["paths"]["broker_state_dir"] = str(real.paths.broker_state_dir)


def _one_session_per_machine(raw: dict, real: ProjectConfig) -> None:
    raw["instance_id"] = real.instance_id


def _apply_sibling_checkouts_override(raw: dict, state_dir: Path) -> None:
    lines = sibling_checkouts_named_in(state_dir)
    if lines is not None:
        raw.setdefault("paths", {})[SIBLING_CHECKOUTS_KEY] = lines


def _for_a_branch_from_before_the_rename(raw: dict) -> None:
    paths = raw["paths"]
    paths[SIBLING_CHECKOUTS_KEY_BEFORE_THE_RENAME] = paths[SIBLING_CHECKOUTS_KEY]


def _a_branch_from_before_the_browser_went_opens_none(raw: dict) -> None:
    for either_spelling in ("random_faves_browser", "random_favs_browser"):
        raw[either_spelling] = {**raw.get(either_spelling, {}), "enabled": False}


def _apply_origenerator_checkout_override(raw: dict, state_dir: Path) -> None:
    lines = override_lines(state_dir / ORIGENERATOR_DIR_OVERRIDE_NAME)
    if lines is not None:
        raw.setdefault("paths", {})["origenerator_dir"] = lines[0] if lines else ""


def build_branch_config(
    worktree: Path,
    *,
    primary_config_path: Path = DEFAULT_CONFIG_PATH,
    primary: Path | None = None,
) -> Path:
    worktree = worktree.resolve()
    primary = (primary or _the_checkout_fun_time_was_imported_from()).resolve()
    if worktree == primary:
        raise ValueError(
            f"{worktree} is the checkout Fun Time already runs from — launch that one "
            "with launch.vbs.  A branch session needs a worktree of its own, because "
            "the state directory is the one thing it must not share."
        )
    if not (worktree / "fun_time" / "orchestrator.py").is_file():
        raise FileNotFoundError(f"{worktree} is not a Fun Time checkout")

    real = load_config(primary_config_path, project_dir=primary)
    raw = json.loads(primary_config_path.read_text(encoding="utf-8"))
    _pin_paths_to_the_primary(raw, real)

    state_dir = worktree / STATE_DIRNAME
    _give_the_branch_its_own_state(raw, state_dir)
    _the_machines_one_broker_keeps_its_files(raw, real)
    _one_session_per_machine(raw, real)
    _apply_sibling_checkouts_override(raw, state_dir)
    _for_a_branch_from_before_the_rename(raw)
    _a_branch_from_before_the_browser_went_opens_none(raw)
    _apply_origenerator_checkout_override(raw, state_dir)

    mirror_private_overlays(primary, worktree)

    state_dir.mkdir(parents=True, exist_ok=True)
    seed_what_is_costly_to_rebuild(real.paths.state_dir, state_dir)

    destination = state_dir / BRANCH_CONFIG_NAME
    destination.write_text(json.dumps(raw, indent=2), encoding="utf-8")
    return destination


ORCHESTRATOR_MODULES = {False: "fun_time.orchestrator", True: "fun_time_vr.orchestrator"}


def describe_the_session_on_the_taskbar(worktree: Path) -> None:
    shown = preview_marker.shown_as()
    if shown is None:
        return
    describe_taskbar_app(preview_marker.session_identity(shown), TaskbarApp(
        name=preview_marker.app_title(shown),
        icon=preview_marker.icon_file(PROJECT_ICON, shown),
        relaunch=subprocess.list2cmdline(
            ["wscript.exe", str(primary_checkout_of(worktree) / LAUNCHER_NAME), str(worktree)]),
    ))


def launch(worktree: Path, *, vr: bool = False, primary: Path | None = None,
           primary_config_path: Path = DEFAULT_CONFIG_PATH) -> int:
    worktree = worktree.resolve()
    primary = (primary or primary_checkout()).resolve()
    if being_rebuilt(worktree):
        return _refuse(worktree, BEING_REBUILT,
                       f"{worktree} is part way through a rebase or a merge; finish it first.")
    stopped = _why_its_app_would_not_start(
        worktree, primary=primary, config_path=primary_config_path)
    if stopped:
        return _refuse(worktree, stopped.for_him, str(stopped))
    config_path = build_branch_config(
        worktree, primary=primary, primary_config_path=primary_config_path)
    command = [NAMER.named_exe(sys.executable, "Orchestrator"), "-m", ORCHESTRATOR_MODULES[vr],
               "--config", str(config_path)]
    print(f"Running {subprocess.list2cmdline(command)}\n  in {worktree}", flush=True)
    session = subprocess.Popen(
        command, cwd=str(worktree), env={**os.environ, preview_marker.FLAG: "1"},
        stdout=sys.stdout, stderr=sys.stderr, **no_console_window())
    return session.wait()


BEING_REBUILT = ("That branch is being rebuilt right now, so its code is only part way "
                 "changed, and a session opened on it would stop where the change is.")


_LEFT_PART_WAY = ("rebase-merge", "rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD")


def being_rebuilt(worktree: Path) -> bool:
    git_dir = _git_dir(worktree)
    return any((git_dir / left).exists() for left in _LEFT_PART_WAY)


def _git_dir(checkout: Path) -> Path:
    dot_git = checkout / ".git"
    if dot_git.is_file():
        return checkout / dot_git.read_text(encoding="utf-8").split(":", 1)[1].strip()
    return dot_git


def installed_version(repo: str) -> str | None:
    try:
        return importlib.metadata.version(repo)
    except importlib.metadata.PackageNotFoundError:
        return None


@dataclass(frozen=True)
class LibraryOlderThanThePin:
    repo: str
    tag: str
    installed: str | None

    @property
    def installed_text(self) -> str:
        return f"v{self.installed}" if self.installed else "no copy of it"


class AppWouldNotStart(RuntimeError):
    def __init__(self, for_the_agent: str, *, for_him: str):
        super().__init__(for_the_agent)
        self.for_him = for_him


class OutOfDateLibrary(AppWouldNotStart):
    def __init__(self, older: LibraryOlderThanThePin):
        super().__init__(
            f"This branch is built on {older.repo} {older.tag}, and the venv its session runs on has "
            f"{older.installed_text}, so the session would stop at its first import. Name a "
            f"{older.repo} checkout at {older.tag} in state/{SIBLING_CHECKOUTS_OVERRIDE_NAME}, or rebase "
            "it onto a main whose pins this computer has installed, first.",
            for_him=f"That branch is built on {older.repo} {older.tag}, and this computer has "
                    f"{older.installed_text}, so its session would stop as it starts.")


def _version(text: str) -> tuple[int, ...]:
    return tuple(int(part) for part in re.findall(r"\d+", text))


def _named_checkouts(worktree: Path) -> list[str]:
    return sibling_checkouts_named_in(worktree / STATE_DIRNAME) or []


def libraries_older_than_the_pin(worktree: Path) -> list[LibraryOlderThanThePin]:
    pyproject = worktree / "pyproject.toml"
    if not pyproject.is_file():
        return []
    run_from_checkouts = {_family_repo_of(Path(entry)) for entry in _named_checkouts(worktree)}
    older = []
    for repo, tag in pinned_siblings(pyproject).items():
        installed = installed_version(repo)
        if _by_its_name_now(repo) not in run_from_checkouts and (
                installed is None or _version(installed) < _version(tag)):
            older.append(LibraryOlderThanThePin(repo, tag, installed))
    return older


_GIVE_UP_ON_FETCHING_A_TAG_AFTER_SECONDS = 30


def _git_succeeds(checkout: Path, *args: str, timeout: float | None = None) -> bool:
    try:
        return subprocess.run(
            ["git", *args], cwd=str(checkout), capture_output=True, check=False,
            timeout=timeout, **hidden_subprocess_kwargs()).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def _knows(checkout: Path, tag: str) -> bool:
    return _git_succeeds(checkout, "rev-parse", "--verify", "--quiet", f"{tag}^{{commit}}")


def _fetch_the_tag(checkout: Path, tag: str) -> None:
    _git_succeeds(checkout, "fetch", "--quiet", "--no-tags", "origin",
                  f"refs/tags/{tag}:refs/tags/{tag}",
                  timeout=_GIVE_UP_ON_FETCHING_A_TAG_AFTER_SECONDS)


def _carries(checkout: Path, tag: str) -> bool:
    if not _knows(checkout, tag):
        _fetch_the_tag(checkout, tag)
    if not _knows(checkout, tag):
        return True
    return _git_succeeds(checkout, "merge-base", "--is-ancestor", tag, "HEAD")


@dataclass(frozen=True)
class SiblingOlderThanThePin:
    checkout: Path
    repo: str
    tag: str


def _bring_it_up_to_date(older: SiblingOlderThanThePin) -> str:
    return (f"Rebase that checkout onto {older.repo}'s origin/main, or take it out of "
            f"state/{SIBLING_CHECKOUTS_OVERRIDE_NAME}, first.")


class OutOfDateSibling(AppWouldNotStart):
    def __init__(self, older: SiblingOlderThanThePin):
        super().__init__(
            f"{older.checkout} does not carry {older.tag}, the {older.repo} this branch is "
            "built against, so a Main Funestra started with it would lack what the branch "
            "imports. " + _bring_it_up_to_date(older),
            for_him="That branch is set to start its Funestras with an older copy of the code "
                    "the apps share than the one it was built against, so its Main Funestra "
                    "would not come up.")


class OutOfDateForOrigenerator(AppWouldNotStart):
    def __init__(self, older: SiblingOlderThanThePin):
        super().__init__(
            f"{older.checkout} does not carry {older.tag}, the {older.repo} the Origenerator this "
            "session hosts is built against, and the session starts that Origenerator with it "
            "ahead of its own install, so Origenerator would stop at its first import. "
            + _bring_it_up_to_date(older),
            for_him="That branch is set to start Origenerator on an older copy of the code the "
                    "apps share than the one Origenerator is built on, so Origenerator would "
                    "close itself as Fun Time opens and end the session.")


class OrigeneratorWouldNotLaunch(AppWouldNotStart):
    def __init__(self, checkout: Path, said: str):
        super().__init__(
            f"The Origenerator at {checkout} stops as it starts on the checkouts this session "
            f"would run it with: {said}",
            for_him="That branch would start Origenerator on code it cannot run, so Origenerator "
                    "would close itself as Fun Time opens and end the session.")


def _what_the_next_launch_hosts(
        worktree: Path, primary: Path, config_path: Path) -> tuple[Path | None, str | None]:
    if config_path.is_file():
        paths = _checkouts_the_next_launch_runs(worktree, primary, config_path)
        hosted, siblings = paths["origenerator_dir"], paths[SIBLING_CHECKOUTS_KEY]
    else:
        hosted, siblings = hosted_origenerator_checkout(worktree), _named_checkouts(worktree)
    return (Path(hosted) if hosted else None), (os.pathsep.join(siblings) or None)


def why_the_hosted_app_would_not_launch(
        worktree: Path, *, primary: Path, config_path: Path) -> AppWouldNotStart | None:
    hosted, siblings = _what_the_next_launch_hosts(worktree, primary, config_path)
    if hosted is None:
        return None
    from . import origenerator_launch_check  # noqa: PLC0415  (pulls in numpy, the launch must not)
    said = origenerator_launch_check.what_stops_the_hosted_launch(hosted, sibling_checkouts=siblings)
    return OrigeneratorWouldNotLaunch(hosted, said) if said else None


def _checkouts_older_than_the_pins(
        checkouts: list[str], pyproject: Path) -> list[SiblingOlderThanThePin]:
    if not pyproject.is_file():
        return []
    pins = {_by_its_name_now(repo): tag for repo, tag in pinned_siblings(pyproject).items()}
    older = []
    for entry in checkouts:
        checkout = Path(entry)
        repo = _family_repo_of(checkout)
        if repo in pins and not _carries(checkout, pins[repo]):
            older.append(SiblingOlderThanThePin(checkout, repo, pins[repo]))
    return older


def sibling_checkouts_older_than_the_pin(worktree: Path) -> list[SiblingOlderThanThePin]:
    return _checkouts_older_than_the_pins(_named_checkouts(worktree), worktree / "pyproject.toml")


def checkouts_older_than_the_hosted_origenerator_needs(
        worktree: Path, *, primary: Path, config_path: Path) -> list[SiblingOlderThanThePin]:
    named = _named_checkouts(worktree)
    if not named:
        return []
    origenerator = _checkouts_the_next_launch_runs(
        worktree, primary, config_path)["origenerator_dir"]
    if not origenerator:
        return []
    return _checkouts_older_than_the_pins(named, Path(origenerator) / "pyproject.toml")


def _why_its_app_would_not_start(
        worktree: Path, *, primary: Path, config_path: Path) -> AppWouldNotStart | None:
    override = worktree / STATE_DIRNAME / ORIGENERATOR_DIR_OVERRIDE_NAME
    if override.exists() and not override_lines(override):
        return HostsNoOrigenerator(override)
    lacking = libraries_older_than_the_pin(worktree)
    if lacking:
        return OutOfDateLibrary(lacking[0])
    older = sibling_checkouts_older_than_the_pin(worktree)
    if older:
        return OutOfDateSibling(older[0])
    older = checkouts_older_than_the_hosted_origenerator_needs(
        worktree, primary=primary, config_path=config_path)
    if older:
        return OutOfDateForOrigenerator(older[0])
    hosted = hosted_origenerator_checkout(worktree)
    if hosted is not None:
        without = [name for name in HOSTED_APP_PRIVATE_STATE if not (hosted / name).exists()]
        if without:
            return HostedAppWithoutItsOwnState(hosted, without)
    return None


def _family_repo_of(checkout: Path) -> str | None:
    try:
        with (checkout / "pyproject.toml").open("rb") as handle:
            name = tomllib.load(handle).get("project", {}).get("name")
    except (OSError, tomllib.TOMLDecodeError):
        return None
    return _by_its_name_now(name.replace("-", "_")) if name else None


def _by_its_name_now(repo: str) -> str:
    return RENAMED_SIBLINGS.get(repo, repo)


def _the_preview_as_he_knows_it(worktree: Path) -> str:
    preview = preview_marker.preview_of(worktree)
    feature = preview.feature if preview else None
    if not feature or feature in (current_branch(worktree), worktree.name):
        return "this preview"
    return f'the preview of "{feature}"'


def _refuse(worktree: Path, why_he_reads: str, what_the_agent_does: str) -> int:
    state_dir = worktree / STATE_DIRNAME
    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / OUT_OF_DATE_NOTE_NAME).write_text(
        f"Fun Time couldn't start {_the_preview_as_he_knows_it(worktree)}.\n\n"
        f"{why_he_reads}\n\n"
        "Ask the Claude session that gave you this launcher to bring its branch up to date "
        "and make you a new one.\n",
        encoding="utf-8",
    )
    print(f"Refused: {what_the_agent_does}", flush=True)
    return 1


def _machine_config(primary: Path) -> Path:
    return primary / DEFAULT_CONFIG_PATH.name


def _checkouts_the_next_launch_runs(worktree: Path, primary: Path, config_path: Path) -> dict:
    real = load_config(config_path, project_dir=primary)
    raw = {"paths": {
        SIBLING_CHECKOUTS_KEY: [str(path) for path in real.paths.sibling_checkouts],
        "origenerator_dir": str(real.paths.origenerator_dir or ""),
    }}
    _apply_sibling_checkouts_override(raw, worktree / STATE_DIRNAME)
    _apply_origenerator_checkout_override(raw, worktree / STATE_DIRNAME)
    return raw["paths"]


def sibling_checkouts_line(
    worktree: Path, primary: Path, *, config_path: Path | None = None
) -> str:
    checkouts = _checkouts_the_next_launch_runs(
        worktree, primary, config_path or _machine_config(primary))
    dirs = checkouts[SIBLING_CHECKOUTS_KEY]
    siblings_line = (
        f"{SIBLING_CHECKOUTS_KEY}: (empty — every program of the session runs the "
        "shared code its venv installs, so the session would show no branch of that code)"
        if not dirs else f"{SIBLING_CHECKOUTS_KEY}: " + os.pathsep.join(dirs)
    )
    origenerator = checkouts["origenerator_dir"]
    origenerator_line = (
        "origenerator_dir: (none — the session hosts no Origenerator)"
        if not origenerator else f"origenerator_dir: {origenerator}"
    )
    return f"{siblings_line}\n{origenerator_line}"


def branch_label(worktree: Path, branch: str) -> str:
    return worktree.name if branch == DETACHED else branch


def current_branch(worktree: Path) -> str:
    name = _git(["rev-parse", "--abbrev-ref", "HEAD"], worktree).strip()
    return DETACHED if name == "HEAD" else name


def shortcut_name(worktree: Path, branch: str, *, vr: bool = False) -> str:
    stem = as_a_filename(branch_label(worktree, branch))
    return f"{SHORTCUT_PREFIX}{stem}{SHORTCUT_VR_INFIX if vr else ''}{SHORTCUT_SUFFIX}"


def as_a_filename(name: str) -> str:
    return re.sub(RESERVED_IN_FILENAMES, "-", name).strip()


def _generated_shortcuts(folder: Path) -> dict[Path, Path]:
    owned: dict[Path, Path] = {}
    found = read_shortcuts(folder, pattern=f"{SHORTCUT_PREFIX}*{SHORTCUT_SUFFIX}")
    for path, shortcut in found.items():
        match [token.strip('"') for token in shlex.split(shortcut.arguments or "", posix=False)]:
            case [launcher, worktree, *_] if Path(launcher).name.lower() == LAUNCHER_NAME:
                owned[path] = Path(worktree)
    return owned


def prune_stale_shortcuts(primary: Path) -> list[Path]:
    removed: list[Path] = []
    for path, worktree in sorted(_generated_shortcuts(primary).items()):
        if not worktree.is_dir():
            path.unlink()
            removed.append(path)
    return removed


def _patch_of_each(worktree: Path, revisions: str) -> dict[str, str]:
    patches = _git(["patch-id", "--stable"], worktree,
                   stdin=_git(["log", "-p", "--no-color", revisions], worktree))
    return {commit: patch for patch, commit in (line.split() for line in patches.splitlines())}


def commits_missing(worktree: Path, primary: Path) -> int:
    primary_head = _git(["rev-parse", "HEAD"], primary).strip()
    held = set(_patch_of_each(worktree, f"{primary_head}..HEAD").values())
    theirs = _patch_of_each(worktree, f"HEAD..{primary_head}")
    return sum(1 for commit in _git(["rev-list", f"HEAD..{primary_head}"], worktree).split()
               if theirs.get(commit) not in held)


class OutOfDateWorktree(RuntimeError):
    def __init__(self, worktree: Path, missing: int):
        super().__init__(
            f"{worktree} is missing {missing} commit{'' if missing == 1 else 's'} the primary "
            "checkout has, so its launcher can break before it is clicked. Rebase it onto "
            "origin/main first."
        )


HOSTED_APP_PRIVATE_STATE = ("content.local.json", "state/ui_state.json")


class HostedAppWithoutItsOwnState(AppWouldNotStart):
    def __init__(self, checkout: Path, missing: list[str]):
        super().__init__(
            f"{checkout} hosts Origenerator for this session and carries no "
            f"{', no '.join(missing)}. Those are git-ignored, so that checkout opens as a "
            "fresh install: a library it cannot find, nothing open in the gallery. Copy each "
            "from the production Origenerator checkout, then make the shortcut again.",
            for_him="That branch starts an Origenerator that has none of your own settings, so "
                    "it would open on no library at all with nothing in the gallery.")


class HostsNoOrigenerator(AppWouldNotStart):
    def __init__(self, override: Path):
        super().__init__(
            f"{override} is empty, so this worktree's session hosts no Origenerator, and a "
            "session that hosts none stops as it starts. Name the Origenerator checkout in it, "
            "or delete it to host the production checkout's, then make the shortcut again.",
            for_him="That branch would start without Origenerator, so Fun Time would stop as it "
                    "starts.")


def hosted_origenerator_checkout(worktree: Path) -> Path | None:
    lines = override_lines(worktree / STATE_DIRNAME / ORIGENERATOR_DIR_OVERRIDE_NAME)
    return Path(lines[0]) if lines else None


def write_launch_shortcut(
    worktree: Path, *, primary: Path | None = None, vr: bool = False
) -> Path:
    primary = (primary or primary_checkout()).resolve()
    worktree = worktree.resolve()
    launcher = primary / LAUNCHER_NAME
    if not launcher.is_file():
        raise FileNotFoundError(
            f"{launcher} is missing — the primary checkout has to be on a main that "
            "carries the branch launcher before a shortcut to it can run."
        )
    missing = commits_missing(worktree, primary)
    if missing:
        raise OutOfDateWorktree(worktree, missing)
    stopped = _why_its_app_would_not_start(
        worktree, primary=primary, config_path=_machine_config(primary)
    ) or why_the_hosted_app_would_not_launch(
        worktree, primary=primary, config_path=_machine_config(primary))
    if stopped:
        raise stopped
    branch = current_branch(worktree)
    destination = worktree / shortcut_name(worktree, branch, vr=vr)
    arguments = [str(launcher), str(worktree), branch]
    if vr:
        arguments.append(VR_LAUNCH_FLAG)
    write_shortcut(str(destination), Shortcut(
        # wscript rather than the .vbs itself: a shortcut's target has to be an
        # executable for arguments to reach the script.
        target=str(Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "wscript.exe"),
        arguments=subprocess.list2cmdline(arguments),
        working_directory=str(primary),
        icon=str(primary / (VR_ICON_NAME if vr else DESKTOP_ICON_NAME)),
        description=f"Run Fun Time{' VR' if vr else ''} on {branch}",
    ))
    prune_stale_shortcuts(primary)
    return destination


def remove_launch_shortcut(worktree: Path, *, primary: Path | None = None) -> list[Path]:
    primary = (primary or primary_checkout()).resolve()
    worktree = worktree.resolve()
    removed: list[Path] = []
    for folder in (worktree, primary):
        for path, target in _generated_shortcuts(folder).items():
            if target == worktree:
                path.unlink()
                removed.append(path)
    prune_stale_shortcuts(primary)
    return removed


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Run a Fun Time session from a branch worktree.")
    ap.add_argument("worktree", nargs="?", help="The worktree to run the session from.")
    ap.add_argument(
        "--shortcut",
        nargs="?",
        const=".",
        metavar="WORKTREE",
        help="Write WORKTREE's launcher (default: this checkout's) into WORKTREE, "
             "print its path, and exit.",
    )
    ap.add_argument(
        "--remove-shortcut",
        nargs="?",
        const=".",
        metavar="WORKTREE",
        help="Take WORKTREE's launcher (default: this checkout's) back out once its "
             "work has landed, and exit.",
    )
    ap.add_argument(
        "--vr",
        action="store_true",
        help="Aim at the headset: Fun Time VR's orchestrator instead of the desktop one, "
             "and a launcher named for it. Applies to --shortcut and to running a session.",
    )
    return ap


def _mark_what_the_console_cannot_print() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _mark_what_the_console_cannot_print()
    if args.shortcut:
        target = (_the_checkout_fun_time_was_imported_from() if args.shortcut == "."
                  else Path(args.shortcut))
        try:
            print(write_launch_shortcut(target, vr=args.vr))
        except (OutOfDateWorktree, AppWouldNotStart) as refused:
            print(f"No launcher written: {refused}", file=sys.stderr)
            return 1
        print(sibling_checkouts_line(target, primary_checkout()))
        return 0
    if args.remove_shortcut:
        target = (_the_checkout_fun_time_was_imported_from() if args.remove_shortcut == "."
                  else Path(args.remove_shortcut))
        removed = remove_launch_shortcut(target)
        for path in removed:
            print(path)
        if not removed:
            print(f"No launcher was there for {target}")
        return 0
    if not args.worktree:
        parser.error("give the worktree to run a session from, or --shortcut to make its launcher")
    return launch(Path(args.worktree), vr=args.vr)


if __name__ == "__main__":
    raise SystemExit(main())
