from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from app_support.siblings import primary_checkout_of
from app_support.win32 import Shortcut as ShortcutToWrite
from app_support.win32 import mutex_name, write_shortcut
from funestra.genau_settings import GenauSettings
from shared_ui.preview import Preview

from fun_time import branch_session, origenerator_launch_check, preview_marker
from fun_time.config import ProjectConfig, load_config
from fun_time.project_paths import HOTKEY_SCRIPT_NAME
from fun_time.shortcuts import Shortcut, read_shortcuts
from fun_time.single_instance import MUTEX_ORCHESTRATOR
from tests.git_repo import git


def _shortcut_at(primary, path) -> Shortcut:
    pattern = f"{branch_session.SHORTCUT_PREFIX}*{branch_session.SHORTCUT_SUFFIX}"
    return read_shortcuts(primary, pattern=pattern)[path]

REPO_DIR = Path(__file__).resolve().parent.parent

SIBLINGS_BESIDE_THE_PRIMARY_NOT_THE_WORKTREE = ["../funestra", "../shared_ui"]


def _write_a_config_relative_where_the_real_one_is(path: Path, **paths: str) -> Path:
    raw = {
        "paths": {
            **paths,
            "ahk_exe": "C:/Program Files/AutoHotkey/v2/AutoHotkey64.exe",
            "python_exe": ".venv/Scripts/pythonw.exe",
            "main_player_library_dirs": ["C:/library/main"],
            "genau_dir": "C:/library/genau",
            "state_dir": "state",
            "genau_config_path": "C:/genau/genau_config.json",
            "genau_python_exe": "C:/genau/.venv/Scripts/pythonw.exe",
            "sibling_checkouts": SIBLINGS_BESIDE_THE_PRIMARY_NOT_THE_WORKTREE,
            "broker_tray_launcher": "../broker/launch_broker_tray.vbs",
        },
        "layout": {
            "primary_monitor": 1,
            "secondary_monitor": 2,
            "main_top_ratio": 0.72,
            "landscape_width_ratio": 0.66,
        },
        "audio_companion": {"host": "127.0.0.1", "port": 50556},
        "random_faves_browser": {
            "enabled": True,
            "shortcut_path": "Example Chrome.lnk",
            "user_data_dir": "C:/Chrome/User Data",
            "profile_name": "Example",
            "open_count": 10,
            "lazy_load": True,
        },
        "voice_control": {"enabled": True, "model_path": "vosk-model-small-en-us-0.15"},
        "regen": {
            "generate_video_url": "https://example.com/video",
            "generate_image_url": "https://example.com/create",
            "media_root": "generated",
            "metadata_root": "C:/metadata",
        },
        "vr": {"library_dirs": ["vr"]},
    }
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


def _make_checkout(root: Path) -> Path:
    (root / "fun_time" / "static").mkdir(parents=True)
    (root / "fun_time" / "orchestrator.py").write_text("", encoding="utf-8")
    return root


@pytest.fixture
def checkouts(tmp_path: Path) -> SimpleNamespace:
    primary = _make_checkout(tmp_path / "fun_time")
    worktree = _make_checkout(tmp_path / "fun_time" / ".claude" / "worktrees" / "branch")
    return SimpleNamespace(
        primary=primary,
        worktree=worktree,
        config_path=_write_a_config_relative_where_the_real_one_is(primary / "fun_time_config.json"),
    )


def _live_and_branch(checkouts) -> tuple[ProjectConfig, ProjectConfig]:
    live = load_config(checkouts.config_path, project_dir=checkouts.primary)
    branch_config = branch_session.build_branch_config(
        checkouts.worktree,
        primary_config_path=checkouts.config_path,
        primary=checkouts.primary,
    )
    return live, load_config(branch_config, project_dir=checkouts.worktree)


def test_the_shortcut_line_names_the_sibling_checkouts_the_launch_will_run(checkouts):
    line = branch_session.sibling_checkouts_line(
        checkouts.worktree, checkouts.primary, config_path=checkouts.config_path)

    assert line.startswith("sibling_checkouts: ")
    assert "funestra" in line
    assert "shared_ui" in line


def test_the_shortcut_line_says_when_the_chain_is_empty(checkouts):
    raw = json.loads(checkouts.config_path.read_text(encoding="utf-8"))
    raw["paths"]["sibling_checkouts"] = []
    checkouts.config_path.write_text(json.dumps(raw), encoding="utf-8")

    line = branch_session.sibling_checkouts_line(
        checkouts.worktree, checkouts.primary, config_path=checkouts.config_path)

    assert "the shared code its venv installs" in line
    assert "the session would show no branch of that code" in line


def test_the_shortcut_line_reads_the_worktrees_own_override_first(checkouts):
    _name_sibling_checkouts(checkouts.worktree, "C:/checkouts/funestra-fix\n")

    line = branch_session.sibling_checkouts_line(
        checkouts.worktree, checkouts.primary, config_path=checkouts.config_path)

    assert "funestra-fix" in line
    assert "shared_ui" not in line


def test_every_path_a_branch_session_reads_is_the_one_the_live_session_reads(checkouts):
    live, branch = _live_and_branch(checkouts)

    assert replace(branch.paths, state_dir=live.paths.state_dir) == live.paths
    assert branch.regen == live.regen
    assert branch.vr == live.vr
    assert branch.audio_companion == live.audio_companion
    assert branch.loopback_port == live.loopback_port


def test_a_branch_session_plays_genau_on_the_live_sessions_numbers(checkouts):
    live = json.loads(checkouts.config_path.read_text(encoding="utf-8"))
    live["genau"] = {"beats_per_loop": 2.0}
    checkouts.config_path.write_text(json.dumps(live), encoding="utf-8")

    branch_config = branch_session.build_branch_config(
        checkouts.worktree,
        primary_config_path=checkouts.config_path,
        primary=checkouts.primary,
    )

    assert GenauSettings.read(branch_config).beats_per_loop == 2.0


@pytest.mark.parametrize("key", ["genau_dir", "genau_python_exe", "genau_config_path"])
def test_a_genau_key_no_session_reads_stays_out_of_the_branch_config(checkouts, key):
    branch_config = branch_session.build_branch_config(
        checkouts.worktree,
        primary_config_path=checkouts.config_path,
        primary=checkouts.primary,
    )

    assert key not in json.loads(branch_config.read_text(encoding="utf-8"))["paths"]


def test_the_branch_session_keeps_its_state_inside_the_worktree(checkouts):
    live, branch = _live_and_branch(checkouts)

    assert branch.paths.state_dir == checkouts.worktree / branch_session.STATE_DIRNAME
    assert branch.paths.state_dir != live.paths.state_dir


def test_the_broker_keeps_its_own_corner_of_state_in_the_primary(checkouts):
    live, branch = _live_and_branch(checkouts)

    assert branch.paths.broker_state_dir == live.paths.state_dir
    assert branch.paths.broker_state_dir != branch.paths.state_dir
    assert [
        path.parent
        for path in (
            branch.broker_cmd_file,
            branch.broker_mode_file,
        )
    ] == [live.paths.state_dir] * 2


def test_a_key_this_generator_has_never_heard_of_rides_through_as_written(checkouts):
    raw = json.loads(checkouts.config_path.read_text(encoding="utf-8"))
    raw["paths"]["only_the_branch_reads_this"] = "C:/elsewhere/thing"
    checkouts.config_path.write_text(json.dumps(raw), encoding="utf-8")

    written = branch_session.build_branch_config(
        checkouts.worktree, primary_config_path=checkouts.config_path, primary=checkouts.primary)

    paths = json.loads(written.read_text(encoding="utf-8"))["paths"]
    assert paths["only_the_branch_reads_this"] == "C:/elsewhere/thing"


def test_an_unset_optional_is_not_written_as_a_file_called_none(checkouts):
    written = branch_session.build_branch_config(
        checkouts.worktree, primary_config_path=checkouts.config_path, primary=checkouts.primary)

    assert "origenerator_dir" not in json.loads(written.read_text(encoding="utf-8"))["paths"]


def test_a_branch_shares_the_live_sessions_ports_and_hotkey_shell_and_its_mutex(checkouts):
    live, branch = _live_and_branch(checkouts)

    assert "#SingleInstance Force" in (REPO_DIR / HOTKEY_SCRIPT_NAME).read_text(encoding="utf-8")
    assert branch.paths.ahk_exe == live.paths.ahk_exe
    assert (branch.audio_companion.port, branch.loopback_port, branch.osr2_slot_port) == (
        live.audio_companion.port, live.loopback_port, live.osr2_slot_port)
    assert branch.instance_id == live.instance_id
    assert mutex_name(MUTEX_ORCHESTRATOR, branch.instance_id) == mutex_name(
        MUTEX_ORCHESTRATOR, live.instance_id
    )


def _name_sibling_checkouts(worktree: Path, text: str) -> None:
    state = worktree / branch_session.STATE_DIRNAME
    state.mkdir(parents=True, exist_ok=True)
    (state / branch_session.SIBLING_CHECKOUTS_OVERRIDE_NAME).write_text(text, encoding="utf-8")


def _names_sibling_checkout(worktree: Path, checkout: Path) -> None:
    _name_sibling_checkouts(worktree, f"{checkout}\n")


def test_a_worktree_can_name_the_sibling_checkouts_its_own_session_runs(checkouts):
    _name_sibling_checkouts(checkouts.worktree, "C:/funestra/.claude/worktrees/mine\n")

    _live, branch = _live_and_branch(checkouts)

    assert branch.paths.sibling_checkouts == (Path("C:/funestra/.claude/worktrees/mine"),)


def test_an_empty_override_means_the_plain_install_whatever_the_machine_says(checkouts):
    _name_sibling_checkouts(checkouts.worktree, "# nothing of ours\n\n")

    live, branch = _live_and_branch(checkouts)

    assert live.paths.sibling_checkouts != ()
    assert branch.paths.sibling_checkouts == ()


def test_without_an_override_the_machines_own_answer_rides_through(checkouts):
    live, branch = _live_and_branch(checkouts)

    assert branch.paths.sibling_checkouts == live.paths.sibling_checkouts


def test_one_worktrees_sibling_checkouts_reach_no_other_session(checkouts):
    other = _make_checkout(checkouts.primary / ".claude" / "worktrees" / "other")
    machine_config = checkouts.config_path.read_text(encoding="utf-8")
    _name_sibling_checkouts(checkouts.worktree, "C:/funestra/.claude/worktrees/mine\n")

    live, _branch = _live_and_branch(checkouts)
    others = branch_session.build_branch_config(
        other, primary_config_path=checkouts.config_path, primary=checkouts.primary)

    assert load_config(others, project_dir=other).paths.sibling_checkouts == live.paths.sibling_checkouts
    assert checkouts.config_path.read_text(encoding="utf-8") == machine_config


@pytest.mark.parametrize("override", ["C:/funestra/.claude/worktrees/mine\n", None])
def test_a_branch_that_still_reads_the_old_key_gets_its_checkouts_there_too(checkouts, override):
    if override is not None:
        _name_sibling_checkouts(checkouts.worktree, override)

    written = branch_session.build_branch_config(
        checkouts.worktree, primary_config_path=checkouts.config_path, primary=checkouts.primary)

    paths = json.loads(written.read_text(encoding="utf-8"))["paths"]
    assert paths["genau_project_dirs"] == paths["sibling_checkouts"]
    assert paths["sibling_checkouts"]


@pytest.mark.parametrize("either_spelling", ["random_faves_browser", "random_favs_browser"])
def test_a_branch_from_before_the_browser_went_opens_no_browser(checkouts, either_spelling):
    machine = json.loads(checkouts.config_path.read_text(encoding="utf-8"))
    machine[either_spelling] = machine.pop("random_faves_browser")
    checkouts.config_path.write_text(json.dumps(machine), encoding="utf-8")

    written = branch_session.build_branch_config(
        checkouts.worktree, primary_config_path=checkouts.config_path, primary=checkouts.primary)

    raw = json.loads(written.read_text(encoding="utf-8"))
    assert raw["random_faves_browser"]["enabled"] is False
    assert raw["random_favs_browser"]["enabled"] is False


def test_the_override_full_of_this_machines_paths_is_kept_where_git_ignores_it(checkouts):
    _name_sibling_checkouts(checkouts.worktree, "C:/funestra/.claude/worktrees/mine\n")

    assert branch_session._named_checkouts(checkouts.worktree) == [
        "C:/funestra/.claude/worktrees/mine"]
    ignored = (REPO_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert f"{branch_session.STATE_DIRNAME}/" in ignored


def test_the_generated_config_lands_where_git_ignores_it(checkouts):
    written = branch_session.build_branch_config(
        checkouts.worktree,
        primary_config_path=checkouts.config_path,
        primary=checkouts.primary,
    )

    assert written == checkouts.worktree / "state" / branch_session.BRANCH_CONFIG_NAME
    ignored = (REPO_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "state/" in ignored


def test_the_primary_checkout_is_refused(checkouts):
    with pytest.raises(ValueError, match=r"launch\.vbs"):
        branch_session.build_branch_config(
            checkouts.primary,
            primary_config_path=checkouts.config_path,
            primary=checkouts.primary,
        )


def test_a_directory_that_is_not_a_checkout_is_refused(checkouts, tmp_path):
    empty = tmp_path / "not-a-checkout"
    empty.mkdir()

    with pytest.raises(FileNotFoundError, match="not a Fun Time checkout"):
        branch_session.build_branch_config(
            empty, primary_config_path=checkouts.config_path, primary=checkouts.primary
        )


def test_a_branch_session_reads_his_overlays_not_the_committed_example(checkouts):
    (checkouts.primary / "content.local.json").write_text(
        json.dumps({"studios": ["Example Studio"]}), encoding="utf-8"
    )
    userscript = checkouts.primary / "fun_time" / "static" / "regen_autofill.user.js"
    userscript.write_text("// autofill", encoding="utf-8")

    branch_session.build_branch_config(
        checkouts.worktree,
        primary_config_path=checkouts.config_path,
        primary=checkouts.primary,
    )

    assert json.loads((checkouts.worktree / "content.local.json").read_text(encoding="utf-8")) == {
        "studios": ["Example Studio"]
    }
    assert (
        checkouts.worktree / "fun_time" / "static" / "regen_autofill.user.js"
    ).read_text(encoding="utf-8") == "// autofill"


@pytest.fixture
def repo_with_worktrees(tmp_path: Path) -> SimpleNamespace:
    primary = tmp_path / "primary"
    primary.mkdir()
    git(primary, "-c", "init.defaultBranch=main", "init")
    (primary / "readme.txt").write_text("example", encoding="utf-8")
    git(primary, "add", "readme.txt")
    git(primary, "commit", "-m", "First commit", when="2026-01-01T12:00:00")

    older = tmp_path / "older"
    newer = tmp_path / "newer"
    git(primary, "worktree", "add", "-b", "example/older", str(older))
    git(older, "commit", "--allow-empty", "-m", "Older work", when="2026-02-01T12:00:00")
    git(primary, "worktree", "add", "-b", "example/newer", str(newer))
    git(newer, "commit", "--allow-empty", "-m", "Newer work", when="2026-03-01T12:00:00")
    return SimpleNamespace(primary=primary, older=older, newer=newer)


def test_the_primary_is_found_from_a_worktree(repo_with_worktrees):
    assert primary_checkout_of(repo_with_worktrees.newer).resolve() == (
        repo_with_worktrees.primary.resolve()
    )


@pytest.fixture
def primary_with_launcher(repo_with_worktrees) -> SimpleNamespace:
    (repo_with_worktrees.primary / branch_session.LAUNCHER_NAME).write_text("' launcher", encoding="utf-8")
    (repo_with_worktrees.primary / "icon.ico").write_bytes(b"\x00")
    return repo_with_worktrees


pytestmark_shortcut = pytest.mark.skipif(
    sys.platform != "win32", reason="writes a real Windows shortcut"
)


@pytestmark_shortcut
def test_the_shortcut_stays_out_of_the_folder_every_agent_sweeps(primary_with_launcher):
    written = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )

    assert written == primary_with_launcher.newer / "Verify example-newer.lnk"
    assert branch_session._generated_shortcuts(primary_with_launcher.newer) == {
        written: primary_with_launcher.newer.resolve()
    }
    assert branch_session._generated_shortcuts(primary_with_launcher.primary) == {}, (
        "his Fun Time folder gains nothing"
    )


@pytestmark_shortcut
def test_a_shortcut_runs_the_launcher_that_is_current_when_it_is_clicked(primary_with_launcher):
    written = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )

    found = _shortcut_at(primary_with_launcher.newer, written)

    assert Path(found.target).name.lower() == "wscript.exe"
    assert branch_session.LAUNCHER_NAME in found.arguments


@pytestmark_shortcut
def test_the_shortcut_carries_the_branch_name_for_a_failed_launch_to_show(primary_with_launcher):
    written = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )

    found = _shortcut_at(primary_with_launcher.newer, written)

    assert "example/newer" in found.arguments


@pytestmark_shortcut
def test_a_vr_shortcut_names_itself_and_asks_the_launcher_for_the_headset(primary_with_launcher):
    written = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary, vr=True
    )

    assert written == primary_with_launcher.newer / "Verify example-newer in VR.lnk"
    found = _shortcut_at(primary_with_launcher.newer, written)
    assert Path(found.target).name.lower() == "wscript.exe"
    assert branch_session.LAUNCHER_NAME in found.arguments
    assert branch_session.VR_LAUNCH_FLAG in found.arguments
    assert branch_session._generated_shortcuts(primary_with_launcher.newer) == {
        written: primary_with_launcher.newer.resolve()
    }


@pytestmark_shortcut
def test_both_flavours_of_one_branch_come_back_out_together(primary_with_launcher):
    desktop = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )
    headset = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary, vr=True
    )

    removed = branch_session.remove_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )

    assert sorted(removed) == sorted([desktop, headset])
    assert not desktop.exists()
    assert not headset.exists()


@pytestmark_shortcut
def test_one_the_old_placement_left_in_his_folder_is_swept_when_its_branch_goes(
    primary_with_launcher,
):
    written = branch_session.write_launch_shortcut(
        primary_with_launcher.older, primary=primary_with_launcher.primary
    )
    legacy = primary_with_launcher.primary / written.name
    shutil.move(written, legacy)
    shutil.rmtree(primary_with_launcher.older)

    branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )

    assert not legacy.exists()
    assert (primary_with_launcher.newer / "Verify example-newer.lnk").is_file()


@pytestmark_shortcut
def test_the_sweep_among_his_own_files_deletes_only_what_names_the_branch_launcher(
        primary_with_launcher, tmp_path):
    decoy = primary_with_launcher.primary / "Verify something of his own.lnk"
    write_shortcut(str(decoy), ShortcutToWrite(
        target=str(tmp_path / "nothing.exe"),
        working_directory=str(tmp_path),
        description="his own",
    ))

    branch_session.prune_stale_shortcuts(primary_with_launcher.primary)

    assert decoy.is_file()


def test_a_worktree_on_no_branch_is_named_after_its_directory():
    detached = Path("C:/checkouts/.claude/worktrees/wonderful-ellis-fbdb9e")

    assert branch_session.shortcut_name(detached, branch_session.DETACHED) == (
        "Verify wonderful-ellis-fbdb9e.lnk"
    )


def test_a_shortcut_is_named_for_the_branch_an_agent_tells_him():
    a_folder_slug_he_never_saw = Path("C:/checkouts/.claude/worktrees/wonderful-ellis-fbdb9e")

    assert branch_session.shortcut_name(a_folder_slug_he_never_saw, "claude/some-branch") == (
        "Verify claude-some-branch.lnk"
    )


def test_a_vr_branch_says_so_in_its_own_filename():
    assert branch_session.shortcut_name(Path("C:/wt"), "claude/some-branch", vr=True) == (
        "Verify claude-some-branch in VR.lnk"
    )


def test_no_shortcut_is_written_to_a_launcher_a_click_would_find_missing(repo_with_worktrees):
    with pytest.raises(FileNotFoundError, match=branch_session.LAUNCHER_NAME):
        branch_session.write_launch_shortcut(
            repo_with_worktrees.newer, primary=repo_with_worktrees.primary
        )


def _commit_a_file(repo: Path, name: str, message: str) -> None:
    (repo / name).write_text(message, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-m", message, when="2026-04-01T12:00:00")


def test_a_shortcut_is_refused_for_a_worktree_missing_work_the_primary_has(primary_with_launcher):
    git(primary_with_launcher.primary, "commit", "--allow-empty", "-m",
         "Work that landed after the branch was cut", when="2026-04-01T12:00:00")

    with pytest.raises(branch_session.OutOfDateWorktree, match=r"missing 1 commit\b.*origin/main"):
        branch_session.write_launch_shortcut(
            primary_with_launcher.newer, primary=primary_with_launcher.primary
        )

    assert not (primary_with_launcher.primary / "Verify example-newer.lnk").exists()


def test_a_worktree_holding_a_copy_of_the_hotfix_production_runs_misses_nothing(
        repo_with_worktrees):
    for checkout in (repo_with_worktrees.primary, repo_with_worktrees.newer):
        _commit_a_file(checkout, "hotfix.txt", "A hotfix production runs")

    assert branch_session.commits_missing(
        repo_with_worktrees.newer, repo_with_worktrees.primary) == 0


def test_a_shortcut_is_refused_for_a_branch_built_on_a_library_newer_than_this_computer_has(
        primary_with_launcher, monkeypatch):
    _pin(primary_with_launcher.newer, "shared_ui", "v0.1.185")
    monkeypatch.setattr(branch_session, "installed_version", {"shared_ui": "0.1.180"}.get)

    with pytest.raises(branch_session.OutOfDateLibrary, match=r"shared_ui v0\.1\.185"):
        branch_session.write_launch_shortcut(
            primary_with_launcher.newer, primary=primary_with_launcher.primary
        )


def test_a_shortcut_is_refused_when_the_hosted_app_carries_none_of_its_own_state(
        primary_with_launcher, tmp_path):
    hosted = tmp_path / "origenerator-worktree"
    hosted.mkdir()
    state = primary_with_launcher.newer / branch_session.STATE_DIRNAME
    state.mkdir(exist_ok=True)
    (state / branch_session.ORIGENERATOR_DIR_OVERRIDE_NAME).write_text(
        f"{hosted}\n", encoding="utf-8")

    with pytest.raises(branch_session.HostedAppWithoutItsOwnState,
                       match=re.escape("content.local.json")):
        branch_session.write_launch_shortcut(
            primary_with_launcher.newer, primary=primary_with_launcher.primary)

    assert not list(primary_with_launcher.newer.glob("*.lnk"))


def test_a_shortcut_is_refused_for_a_worktree_that_says_its_session_hosts_no_origenerator(
        primary_with_launcher):
    state = primary_with_launcher.newer / branch_session.STATE_DIRNAME
    state.mkdir(exist_ok=True)
    (state / branch_session.ORIGENERATOR_DIR_OVERRIDE_NAME).write_text("", encoding="utf-8")

    with pytest.raises(branch_session.HostsNoOrigenerator, match="hosts no Origenerator") as refused:
        branch_session.write_launch_shortcut(
            primary_with_launcher.newer, primary=primary_with_launcher.primary)

    assert not list(primary_with_launcher.newer.glob("*.lnk"))
    assert refused.value.for_him == (
        "That branch would start without Origenerator, so Fun Time would stop as it starts.")
    assert "Satellites" not in str(refused.value)


@pytestmark_shortcut
def test_a_shortcut_is_written_once_the_hosted_app_has_its_own_state(
        primary_with_launcher, tmp_path):
    hosted = tmp_path / "origenerator-worktree"
    (hosted / "state").mkdir(parents=True)
    (hosted / "content.local.json").write_text("{}", encoding="utf-8")
    (hosted / "state" / "ui_state.json").write_text("{}", encoding="utf-8")
    state = primary_with_launcher.newer / branch_session.STATE_DIRNAME
    state.mkdir(exist_ok=True)
    (state / branch_session.ORIGENERATOR_DIR_OVERRIDE_NAME).write_text(
        f"{hosted}\n", encoding="utf-8")

    written = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary)

    assert written.exists()


def test_a_shortcut_is_refused_when_the_hosted_app_would_not_launch_on_its_checkouts(
        primary_with_launcher, tmp_path, monkeypatch):
    hosted = tmp_path / "origenerator-worktree"
    (hosted / "state").mkdir(parents=True)
    (hosted / "content.local.json").write_text("{}", encoding="utf-8")
    (hosted / "state" / "ui_state.json").write_text("{}", encoding="utf-8")
    state = primary_with_launcher.newer / branch_session.STATE_DIRNAME
    state.mkdir(exist_ok=True)
    (state / branch_session.ORIGENERATOR_DIR_OVERRIDE_NAME).write_text(
        f"{hosted}\n", encoding="utf-8")
    asked = []

    def it_cannot_import(checkout, **kwargs):
        asked.append(checkout)
        return "ImportError: cannot import name 'ExamplePainter' from 'funestra.example'"

    monkeypatch.setattr(origenerator_launch_check, "what_stops_the_hosted_launch", it_cannot_import)

    with pytest.raises(branch_session.OrigeneratorWouldNotLaunch,
                       match="ExamplePainter") as refused:
        branch_session.write_launch_shortcut(
            primary_with_launcher.newer, primary=primary_with_launcher.primary)

    assert asked == [hosted]
    assert not list(primary_with_launcher.newer.glob("*.lnk"))
    assert "Origenerator" in refused.value.for_him


def test_the_config_build_is_wired_to_the_seeding(checkouts):
    state = checkouts.primary / "state"
    state.mkdir(parents=True)
    (state / "watch_stats.json").write_text(
        json.dumps({"C:/library/main/one.mp4": {"seconds": 90}}), encoding="utf-8"
    )

    branch_config = branch_session.build_branch_config(
        checkouts.worktree, primary_config_path=checkouts.config_path, primary=checkouts.primary
    )

    branch_state = branch_config.parent
    assert json.loads(
        (branch_state / "watch_stats.json").read_text(encoding="utf-8")
    ) == {"C:/library/main/one.mp4": {"seconds": 90}}


@pytestmark_shortcut
def test_an_agent_takes_its_shortcut_back_out_once_the_work_lands(primary_with_launcher):
    written = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )

    removed = branch_session.remove_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )

    assert removed == [written]
    assert not written.exists()


@pytestmark_shortcut
def test_removing_a_shortcut_leaves_every_other_branch_alone(primary_with_launcher):
    mine = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )
    someone_elses = branch_session.write_launch_shortcut(
        primary_with_launcher.older, primary=primary_with_launcher.primary
    )

    branch_session.remove_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )

    assert not mine.exists()
    assert someone_elses.is_file()


@pytestmark_shortcut
def test_a_launcher_written_before_its_branch_was_renamed_still_comes_out(primary_with_launcher):
    written = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )
    git(primary_with_launcher.newer, "branch", "-m", "example/renamed")

    removed = branch_session.remove_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )

    assert removed == [written]
    assert not written.exists()


@pytestmark_shortcut
def test_one_the_old_placement_left_in_his_folder_still_comes_out_on_landing(
    primary_with_launcher,
):
    written = branch_session.write_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )
    legacy = primary_with_launcher.primary / written.name
    shutil.move(written, legacy)

    removed = branch_session.remove_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    )

    assert removed == [legacy]
    assert not legacy.exists()


@pytestmark_shortcut
def test_removing_a_shortcut_that_was_never_written_is_not_an_error(primary_with_launcher):
    assert branch_session.remove_launch_shortcut(
        primary_with_launcher.newer, primary=primary_with_launcher.primary
    ) == []


def _write_origenerator_override(worktree: Path, text: str) -> None:
    state = worktree / branch_session.STATE_DIRNAME
    state.mkdir(parents=True, exist_ok=True)
    (state / branch_session.ORIGENERATOR_DIR_OVERRIDE_NAME).write_text(text, encoding="utf-8")


def test_a_worktree_can_name_the_origenerator_checkout_its_session_hosts(checkouts):
    _write_origenerator_override(checkouts.worktree, "C:/origenerator/.claude/worktrees/mine\n")

    _live, branch = _live_and_branch(checkouts)

    assert branch.paths.origenerator_dir == Path("C:/origenerator/.claude/worktrees/mine")


def test_an_empty_origenerator_override_hosts_none_at_all(checkouts):
    _write_origenerator_override(checkouts.worktree, "# none\n")

    _live, branch = _live_and_branch(checkouts)

    assert branch.paths.origenerator_dir is None


class _RecordedStart:
    def __init__(self):
        self.command: list[str] | None = None
        self.cwd: str | None = None
        self.kwargs: dict = {}

    def __call__(self, command, cwd=None, **kwargs):
        self.command, self.cwd, self.kwargs = list(command), cwd, kwargs
        return SimpleNamespace(wait=lambda: 0)


def _launch_recorded(monkeypatch, tmp_path: Path, **kwargs) -> _RecordedStart:
    recorded = _RecordedStart()
    monkeypatch.setattr(
        branch_session, "build_branch_config", lambda worktree, **_: tmp_path / "cfg.json"
    )
    monkeypatch.setattr(branch_session, "primary_checkout", lambda start=None: tmp_path)
    monkeypatch.setattr(branch_session.subprocess, "Popen", recorded)
    branch_session.launch(tmp_path, **kwargs)
    return recorded


def test_a_branch_session_runs_the_desktop_orchestrator(monkeypatch, tmp_path: Path):
    recorded = _launch_recorded(monkeypatch, tmp_path)

    assert "fun_time.orchestrator" in recorded.command
    assert recorded.cwd == str(tmp_path.resolve())
    assert recorded.kwargs["creationflags"] & subprocess.CREATE_NO_WINDOW


def test_a_branch_session_writes_its_output_into_the_launchers_log(monkeypatch, tmp_path: Path):
    recorded = _launch_recorded(monkeypatch, tmp_path)

    assert recorded.kwargs["stdout"] is sys.stdout
    assert recorded.kwargs["stderr"] is sys.stderr


def test_a_branch_session_logs_how_long_it_took_to_prepare_before_it_starts(
        monkeypatch, tmp_path: Path, capsys):
    monkeypatch.setattr(branch_session, "seconds_since_this_process_started", lambda: 6.04)

    _launch_recorded(monkeypatch, tmp_path)

    assert "Preparing the preview took 6.0s" in capsys.readouterr().out.splitlines()


def test_every_process_of_a_branch_session_is_told_it_is_one(monkeypatch, tmp_path: Path):
    recorded = _launch_recorded(monkeypatch, tmp_path)

    assert recorded.kwargs["env"][preview_marker.FLAG] == "1"
    assert recorded.kwargs["env"]["PATH"] == os.environ["PATH"]


def test_a_vr_branch_session_runs_the_vr_orchestrator(monkeypatch, tmp_path: Path):
    recorded = _launch_recorded(monkeypatch, tmp_path, vr=True)

    assert "fun_time_vr.orchestrator" in recorded.command
    assert "fun_time.orchestrator" not in recorded.command
    assert recorded.cwd == str(tmp_path.resolve())


def _sessions_exit_with(monkeypatch, returncode: int, *, on_quit=lambda: None) -> list[list[str]]:
    real_popen = subprocess.Popen
    sessions: list[list[str]] = []

    def popen(command, *args, **kwargs):
        if command[0] == "git":
            return real_popen(command, *args, **kwargs)
        sessions.append(list(command))
        return SimpleNamespace(wait=lambda: (on_quit(), returncode)[1])

    monkeypatch.setattr(branch_session, "build_branch_config",
                        lambda worktree, **_: worktree / "state" / "cfg.json")
    monkeypatch.setattr(branch_session.subprocess, "Popen", popen)
    return sessions


def _land_work_on_the_primary(checkouts) -> None:
    git(checkouts.primary, "commit", "--allow-empty", "-m",
         "Work that landed after the branch was cut", when="2026-04-01T12:00:00")


def _note_left_in(worktree: Path) -> Path:
    return worktree / "state" / branch_session.OUT_OF_DATE_NOTE_NAME


def test_a_worktree_missing_work_the_primary_has_still_starts(repo_with_worktrees, monkeypatch):
    _land_work_on_the_primary(repo_with_worktrees)
    sessions = _sessions_exit_with(monkeypatch, 0)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary)

    assert returncode == 0
    assert len(sessions) == 1
    assert not _note_left_in(repo_with_worktrees.newer).exists()


def _pin(checkout: Path, repo: str, tag: str, *, project: str = "fun-time") -> None:
    (checkout / "pyproject.toml").write_text(
        f'[project]\nname = "{project}"\ndependencies = [\n'
        f'    "{repo.replace("_", "-")} @ git+https://github.com/haglio/{repo}@{tag}",\n]\n',
        encoding="utf-8")


def test_a_branch_built_on_a_library_newer_than_this_computer_has_is_refused_before_an_app_opens(
        repo_with_worktrees, monkeypatch):
    _pin(repo_with_worktrees.newer, "shared_ui", "v0.1.185")
    monkeypatch.setattr(branch_session, "installed_version", {"shared_ui": "0.1.180"}.get)
    sessions = _sessions_exit_with(monkeypatch, 0)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary)

    assert (returncode, sessions) == (1, [])
    note = _note_left_in(repo_with_worktrees.newer).read_text(encoding="utf-8")
    assert "built on shared_ui v0.1.185, and this computer has v0.1.180" in note


@pytest.mark.parametrize("installed", ["0.1.472", "0.1.480"])
def test_a_branch_built_on_a_library_this_computer_has_or_has_newer_still_starts(
        repo_with_worktrees, monkeypatch, installed):
    _pin(repo_with_worktrees.newer, "player_core", "v0.1.472")
    monkeypatch.setattr(branch_session, "installed_version", {"player_core": installed}.get)
    sessions = _sessions_exit_with(monkeypatch, 0)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary)

    assert (returncode, len(sessions)) == (0, 1)


def test_a_library_the_branch_runs_out_of_its_own_checkout_is_not_asked_of_this_computer(
        repo_with_worktrees, monkeypatch, tmp_path):
    _pin(repo_with_worktrees.newer, "shared_ui", "v0.1.185")
    checkout = tmp_path / "shared_ui"
    checkout.mkdir()
    (checkout / "pyproject.toml").write_text('[project]\nname = "shared-ui"\n', encoding="utf-8")
    _names_sibling_checkout(repo_with_worktrees.newer, checkout)
    monkeypatch.setattr(branch_session, "installed_version", {"shared_ui": "0.1.180"}.get)

    assert branch_session.libraries_older_than_the_pin(repo_with_worktrees.newer) == []


def test_an_engine_pinned_under_its_old_name_and_run_out_of_its_own_checkout_is_not_asked_either(
        repo_with_worktrees, engine_checkouts, monkeypatch):
    _pin(repo_with_worktrees.newer, "player_core", "v0.1.9")
    _names_sibling_checkout(repo_with_worktrees.newer, engine_checkouts.current)
    monkeypatch.setattr(branch_session, "installed_version", {}.get)

    assert branch_session.libraries_older_than_the_pin(repo_with_worktrees.newer) == []


def _stop_part_way_through(worktree: Path, left_behind: str = "rebase-merge") -> None:
    marker = Path(worktree, _git_path(worktree, left_behind))
    if left_behind.startswith("rebase-"):
        marker.mkdir(parents=True)
    else:
        marker.write_text("0" * 40, encoding="utf-8")


def _git_path(worktree: Path, name: str) -> str:
    return subprocess.run(["git", "rev-parse", "--git-path", name], cwd=str(worktree),
                          capture_output=True, text=True, check=True).stdout.strip()


def test_a_worktree_part_way_through_a_rebase_is_refused_before_an_app_opens(
        repo_with_worktrees, monkeypatch):
    _stop_part_way_through(repo_with_worktrees.newer)
    sessions = _sessions_exit_with(monkeypatch, 0)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary)

    assert returncode == 1
    assert sessions == []
    note = _note_left_in(repo_with_worktrees.newer).read_text(encoding="utf-8")
    assert "is being rebuilt right now" in note


@pytest.mark.parametrize("left_behind", ["rebase-apply", "MERGE_HEAD", "CHERRY_PICK_HEAD"])
def test_one_part_way_through_a_merge_is_refused_the_same_way(
        repo_with_worktrees, monkeypatch, left_behind):
    _stop_part_way_through(repo_with_worktrees.newer, left_behind)
    sessions = _sessions_exit_with(monkeypatch, 0)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary)

    assert (returncode, sessions) == (1, [])


def test_a_worktree_carrying_everything_the_primary_has_launches(
        repo_with_worktrees, monkeypatch):
    (repo_with_worktrees.newer / "state").mkdir()
    sessions = _sessions_exit_with(monkeypatch, 0)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary)

    assert returncode == 0
    assert len(sessions) == 1
    assert not _note_left_in(repo_with_worktrees.newer).exists()


def test_a_session_that_fails_on_a_current_worktree_is_not_blamed_on_its_age(
        repo_with_worktrees, monkeypatch):
    (repo_with_worktrees.newer / "state").mkdir()
    _sessions_exit_with(monkeypatch, 1)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary)

    assert returncode == 1
    assert not _note_left_in(repo_with_worktrees.newer).exists()


def test_launch_returns_only_once_the_session_has_quit(repo_with_worktrees, monkeypatch):
    (repo_with_worktrees.newer / "state").mkdir()
    quit_at: list[str] = []
    _sessions_exit_with(monkeypatch, 7, on_quit=lambda: quit_at.append("quit"))

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary)

    assert quit_at == ["quit"]
    assert returncode == 7


def test_a_branchs_session_runs_under_the_name_fun_times_orchestrator_has(repo_with_worktrees, monkeypatch):
    (repo_with_worktrees.newer / "state").mkdir()
    sessions = _sessions_exit_with(monkeypatch, 0)
    monkeypatch.setattr(branch_session.NAMER, "named_exe",
                        lambda exe, role: f"named {role} copy of {Path(exe).name}")

    branch_session.launch(repo_with_worktrees.newer, primary=repo_with_worktrees.primary)

    assert sessions[0][0] == f"named Orchestrator copy of {Path(sys.executable).name}"


def _sibling_repo(tmp_path: Path, repo: str = "funestra", *,
                  named_before_the_tag: str | None = None) -> SimpleNamespace:
    named = repo.replace("_", "-")
    current = tmp_path / repo
    current.mkdir()
    git(current, "-c", "init.defaultBranch=main", "init")
    (current / "pyproject.toml").write_text(
        f'[project]\nname = "{named_before_the_tag or named}"\nversion = "0.1.0"\n',
        encoding="utf-8")
    git(current, "add", "pyproject.toml")
    git(current, "commit", "-m", "The library", when="2026-01-01T12:00:00")
    before_the_tag = tmp_path / f"{repo}_before_the_tag"
    git(current, "worktree", "add", "--detach", str(before_the_tag))
    (current / "pyproject.toml").write_text(
        f'[project]\nname = "{named}"\nversion = "0.1.0"\n', encoding="utf-8")
    git(current, "commit", "--allow-empty", "-am", "What the branch imports",
        when="2026-02-01T12:00:00")
    git(current, "tag", "v0.1.9")
    return SimpleNamespace(current=current, before_the_tag=before_the_tag)


@pytest.fixture
def engine_checkouts(tmp_path: Path) -> SimpleNamespace:
    return _sibling_repo(tmp_path)


def test_no_shortcut_while_a_named_funestra_checkout_lacks_what_the_branch_imports(
        primary_with_launcher, engine_checkouts):
    _pin(primary_with_launcher.newer, "funestra", "v0.1.9")
    _names_sibling_checkout(primary_with_launcher.newer, engine_checkouts.before_the_tag)

    with pytest.raises(branch_session.OutOfDateSibling) as refused:
        branch_session.write_launch_shortcut(
            primary_with_launcher.newer, primary=primary_with_launcher.primary)

    assert str(engine_checkouts.before_the_tag) in str(refused.value)
    assert "v0.1.9" in str(refused.value)
    assert branch_session._generated_shortcuts(primary_with_launcher.newer) == {}


def test_the_shortcut_command_reports_a_refusal_without_a_traceback(
        primary_with_launcher, engine_checkouts, monkeypatch, capsys):
    _pin(primary_with_launcher.newer, "funestra", "v0.1.9")
    _names_sibling_checkout(primary_with_launcher.newer, engine_checkouts.before_the_tag)
    monkeypatch.setattr(branch_session, "primary_checkout",
                        lambda start=None: primary_with_launcher.primary)

    returncode = branch_session.main(["--shortcut", str(primary_with_launcher.newer)])

    assert returncode == 1
    assert "v0.1.9" in capsys.readouterr().err


@pytestmark_shortcut
def test_the_shortcut_command_prints_the_chain_for_the_agent_to_read_first(
        primary_with_launcher, monkeypatch, capsys):
    _write_a_config_relative_where_the_real_one_is(primary_with_launcher.primary / "fun_time_config.json")
    monkeypatch.setattr(branch_session, "primary_checkout",
                        lambda start=None: primary_with_launcher.primary)

    returncode = branch_session.main(["--shortcut", str(primary_with_launcher.newer)])

    shortcut, chain, *_ = capsys.readouterr().out.splitlines()
    assert returncode == 0
    assert shortcut.endswith(".lnk")
    assert chain.startswith("sibling_checkouts: ")


def test_a_pinned_checkout_carrying_the_branchs_pin_is_current(
        repo_with_worktrees, engine_checkouts):
    _pin(repo_with_worktrees.newer, "funestra", "v0.1.9")
    _names_sibling_checkout(repo_with_worktrees.newer, engine_checkouts.current)

    assert branch_session.sibling_checkouts_older_than_the_pin(repo_with_worktrees.newer) == []


def _clone_without_its_tags(source: Path, destination: Path) -> Path:
    git(source.parent, "clone", "--quiet", "--no-tags", "--no-hardlinks", str(source), str(destination))
    return destination


def test_a_pinned_checkout_that_never_fetched_the_pins_tag_fetches_it_and_is_current(
        repo_with_worktrees, engine_checkouts, tmp_path):
    clone = _clone_without_its_tags(engine_checkouts.current, tmp_path / "funestra_clone")
    _pin(repo_with_worktrees.newer, "funestra", "v0.1.9")
    _names_sibling_checkout(repo_with_worktrees.newer, clone)

    assert branch_session.sibling_checkouts_older_than_the_pin(repo_with_worktrees.newer) == []


def test_a_pin_no_copy_of_the_repo_has_is_never_read_as_older(
        repo_with_worktrees, engine_checkouts, tmp_path):
    clone = _clone_without_its_tags(engine_checkouts.current, tmp_path / "funestra_clone")
    _pin(repo_with_worktrees.newer, "funestra", "v0.1.99")
    _names_sibling_checkout(repo_with_worktrees.newer, clone)

    assert branch_session.sibling_checkouts_older_than_the_pin(repo_with_worktrees.newer) == []


def test_a_checkout_from_before_the_engine_was_renamed_is_held_to_the_branchs_pin_too(
        repo_with_worktrees, tmp_path):
    engine = _sibling_repo(tmp_path, named_before_the_tag="player-core")
    _pin(repo_with_worktrees.newer, "funestra", "v0.1.9")
    _names_sibling_checkout(repo_with_worktrees.newer, engine.before_the_tag)

    assert branch_session.sibling_checkouts_older_than_the_pin(repo_with_worktrees.newer) == [
        branch_session.SiblingOlderThanThePin(engine.before_the_tag, "funestra", "v0.1.9")]


def test_a_launch_out_of_a_pinned_checkout_from_before_the_branchs_pin_is_refused_with_a_note(
        repo_with_worktrees, engine_checkouts, monkeypatch):
    _pin(repo_with_worktrees.newer, "funestra", "v0.1.9")
    _names_sibling_checkout(repo_with_worktrees.newer, engine_checkouts.before_the_tag)
    sessions = _sessions_exit_with(monkeypatch, 0)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary)

    assert returncode == 1
    assert sessions == []
    note = _note_left_in(repo_with_worktrees.newer).read_text(encoding="utf-8")
    assert "an older copy of the code the apps share than the one it was built against" in note


def _refused_with_the_preview_named(monkeypatch, repo_with_worktrees, feature: str | None) -> str:
    monkeypatch.setattr(preview_marker, "preview_of", lambda checkout: Preview(feature=feature))
    _stop_part_way_through(repo_with_worktrees.newer)
    branch_session.launch(repo_with_worktrees.newer, primary=repo_with_worktrees.primary)
    return _note_left_in(repo_with_worktrees.newer).read_text(encoding="utf-8")


def test_a_refusal_names_the_preview_by_the_claude_session_that_made_it(
        repo_with_worktrees, monkeypatch):
    note = _refused_with_the_preview_named(monkeypatch, repo_with_worktrees, "Spoken words alone")

    assert note.startswith("Fun Time couldn't start the preview of \"Spoken words alone\".")
    assert "example/newer" not in note


@pytest.mark.parametrize("feature", [None, "example/newer"])
def test_a_refusal_with_no_session_to_name_never_names_the_branch(
        repo_with_worktrees, monkeypatch, feature):
    note = _refused_with_the_preview_named(monkeypatch, repo_with_worktrees, feature)

    assert note.startswith("Fun Time couldn't start this preview.")
    assert "example/newer" not in note


def _origenerator_pinned_to(tmp_path: Path, repo: str) -> Path:
    checkout = tmp_path / "origenerator"
    checkout.mkdir()
    _pin(checkout, repo, "v0.1.9", project="origenerator")
    return checkout


def _hosting_origenerator_pinned_to(primary: Path, tmp_path: Path, repo: str) -> Path:
    return _write_a_config_relative_where_the_real_one_is(
        primary / "fun_time_config.json",
        origenerator_dir=str(_origenerator_pinned_to(tmp_path, repo)))


def test_a_launch_that_would_start_origenerator_on_a_checkout_older_than_its_pin_is_refused(
        repo_with_worktrees, engine_checkouts, tmp_path, monkeypatch):
    config = _hosting_origenerator_pinned_to(repo_with_worktrees.primary, tmp_path, "funestra")
    _names_sibling_checkout(repo_with_worktrees.newer, engine_checkouts.before_the_tag)
    sessions = _sessions_exit_with(monkeypatch, 0)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary, primary_config_path=config)

    assert (returncode, sessions) == (1, [])
    note = _note_left_in(repo_with_worktrees.newer).read_text(encoding="utf-8")
    assert "Origenerator would close itself" in note


def test_a_launch_starting_origenerator_on_a_checkout_that_carries_its_pin_goes_ahead(
        repo_with_worktrees, engine_checkouts, tmp_path, monkeypatch):
    config = _hosting_origenerator_pinned_to(repo_with_worktrees.primary, tmp_path, "funestra")
    _names_sibling_checkout(repo_with_worktrees.newer, engine_checkouts.current)
    sessions = _sessions_exit_with(monkeypatch, 0)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary, primary_config_path=config)

    assert (returncode, len(sessions)) == (0, 1)


def test_the_origenerator_a_worktree_names_for_its_own_session_is_the_one_asked(
        repo_with_worktrees, engine_checkouts, tmp_path, monkeypatch):
    config = _write_a_config_relative_where_the_real_one_is(
        repo_with_worktrees.primary / "fun_time_config.json",
        origenerator_dir=str(tmp_path / "production_origenerator"))
    origenerator = _origenerator_pinned_to(tmp_path, "funestra")
    _write_origenerator_override(repo_with_worktrees.newer, f"{origenerator}\n")
    _names_sibling_checkout(repo_with_worktrees.newer, engine_checkouts.before_the_tag)
    sessions = _sessions_exit_with(monkeypatch, 0)

    returncode = branch_session.launch(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary, primary_config_path=config)

    assert (returncode, sessions) == (1, [])


def test_a_session_that_hosts_no_origenerator_is_not_held_to_origenerators_pins(
        repo_with_worktrees, engine_checkouts, tmp_path):
    config = _hosting_origenerator_pinned_to(repo_with_worktrees.primary, tmp_path, "funestra")
    _write_origenerator_override(repo_with_worktrees.newer, "")
    _names_sibling_checkout(repo_with_worktrees.newer, engine_checkouts.before_the_tag)

    assert branch_session.checkouts_older_than_the_hosted_origenerator_needs(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary, config_path=config) == []


def test_a_shortcut_is_refused_while_it_would_start_origenerator_on_a_checkout_older_than_its_pin(
        primary_with_launcher, engine_checkouts, tmp_path):
    _hosting_origenerator_pinned_to(primary_with_launcher.primary, tmp_path, "funestra")
    _names_sibling_checkout(primary_with_launcher.newer, engine_checkouts.before_the_tag)

    with pytest.raises(branch_session.OutOfDateForOrigenerator) as refused:
        branch_session.write_launch_shortcut(
            primary_with_launcher.newer, primary=primary_with_launcher.primary)

    assert str(engine_checkouts.before_the_tag) in str(refused.value)
    assert "v0.1.9" in str(refused.value)
    assert branch_session._generated_shortcuts(primary_with_launcher.newer) == {}


def test_the_shortcut_command_reports_the_origenerator_refusal_without_a_traceback(
        primary_with_launcher, engine_checkouts, tmp_path, monkeypatch, capsys):
    _hosting_origenerator_pinned_to(primary_with_launcher.primary, tmp_path, "funestra")
    _names_sibling_checkout(primary_with_launcher.newer, engine_checkouts.before_the_tag)
    monkeypatch.setattr(branch_session, "primary_checkout",
                        lambda start=None: primary_with_launcher.primary)

    returncode = branch_session.main(["--shortcut", str(primary_with_launcher.newer)])

    assert returncode == 1
    assert "Origenerator would stop at its first import" in capsys.readouterr().err


@pytest.mark.parametrize(("checkout_named", "pinned_as"), [
    ("player-core", "funestra"),
    ("funestra", "player_core"),
])
def test_the_engine_is_recognized_under_either_of_its_names(
        repo_with_worktrees, tmp_path, checkout_named, pinned_as):
    engine = _sibling_repo(tmp_path, named_before_the_tag=checkout_named)
    config = _hosting_origenerator_pinned_to(repo_with_worktrees.primary, tmp_path, pinned_as)
    _names_sibling_checkout(repo_with_worktrees.newer, engine.before_the_tag)

    older = branch_session.checkouts_older_than_the_hosted_origenerator_needs(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary, config_path=config)

    assert older == [
        branch_session.SiblingOlderThanThePin(engine.before_the_tag, "funestra", "v0.1.9")]


def test_every_checkout_the_worktree_names_is_held_to_origenerators_pins_not_only_the_engine(
        repo_with_worktrees, tmp_path):
    shared_ui = _sibling_repo(tmp_path, "shared_ui")
    config = _hosting_origenerator_pinned_to(repo_with_worktrees.primary, tmp_path, "shared_ui")
    _names_sibling_checkout(repo_with_worktrees.newer, shared_ui.before_the_tag)

    older = branch_session.checkouts_older_than_the_hosted_origenerator_needs(
        repo_with_worktrees.newer, primary=repo_with_worktrees.primary, config_path=config)

    assert older == [
        branch_session.SiblingOlderThanThePin(shared_ui.before_the_tag, "shared_ui", "v0.1.9")]


class TestABranchSessionHasNoPinnedShortcutToDescribeItsButton:
    def _described(self, monkeypatch, tmp_path, *, branch_session_flag: bool) -> dict:
        if branch_session_flag:
            monkeypatch.setenv(preview_marker.FLAG, "1")
        else:
            monkeypatch.delenv(preview_marker.FLAG, raising=False)
        monkeypatch.setattr(preview_marker, "preview_of", lambda checkout: Preview(feature="a feature"))
        monkeypatch.setattr(preview_marker, "INKED_ICON_FOLDER", tmp_path / "inked")
        described: dict = {}
        monkeypatch.setattr(branch_session, "describe_taskbar_app",
                            lambda app_id, app: described.update({app_id: app}))
        primary = tmp_path / "fun_time"
        primary.mkdir()
        git(primary, "init")
        git(primary, "commit", "--allow-empty", "-m", "First commit", when="2026-01-01T12:00:00")
        worktree = primary / ".claude" / "worktrees" / "a-feature"
        git(primary, "worktree", "add", "-b", "example/a-feature", str(worktree))
        branch_session.describe_the_session_on_the_taskbar(worktree)
        return described

    def test_a_branch_session_names_its_button_and_inks_its_letter(self, monkeypatch, tmp_path):
        (app_id, app), = self._described(monkeypatch, tmp_path, branch_session_flag=True).items()

        assert app_id == preview_marker.session_identity(Preview(feature="a feature"))
        assert app.name == "Fun Time \u2014 preview of a feature"
        assert app.icon.parent == tmp_path / "inked"

    def test_its_button_starts_the_same_branch_again(self, monkeypatch, tmp_path):
        (app,) = self._described(monkeypatch, tmp_path, branch_session_flag=True).values()

        assert app.relaunch == subprocess.list2cmdline([
            "wscript.exe", str(tmp_path / "fun_time" / "launch_branch.vbs"),
            str(tmp_path / "fun_time" / ".claude" / "worktrees" / "a-feature")])

    def test_the_live_session_leaves_its_button_to_the_pinned_shortcut(self, monkeypatch, tmp_path):
        assert self._described(monkeypatch, tmp_path, branch_session_flag=False) == {}
