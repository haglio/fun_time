from __future__ import annotations

import ast
import logging
from pathlib import Path
from types import SimpleNamespace

from funestra.program.window import replace_pygames_logo_with
from funestra.zoom_to_fit import ZOOMS_NOTHING

from main_funestra import app


def _the_app_source_a_test_cannot_run() -> ast.Module:
    return ast.parse((Path(__file__).resolve().parents[1] / "main_funestra" / "app.py")
                     .read_text(encoding="utf-8"))


def _function(name: str) -> ast.FunctionDef:
    return next(n for n in ast.walk(_the_app_source_a_test_cannot_run())
                if isinstance(n, ast.FunctionDef) and n.name == name)


def _call(where: ast.AST, spelling: str) -> ast.Call:
    calls = [n for n in ast.walk(where)
             if isinstance(n, ast.Call) and ast.unparse(n.func) == spelling]
    assert len(calls) == 1, f"expected one {spelling}(), found {len(calls)}"
    return calls[0]


def _said(node: ast.AST) -> str:
    return ast.unparse(node)


def _keywords(call: ast.Call) -> dict[str, str]:
    return {keyword.arg: _said(keyword.value) for keyword in call.keywords}


class TestWhatTheFunestraIsHanded:
    def test_the_main_funestra_opens_holding_its_item_with_the_rooms_sound_and_tiling(self):
        given = _keywords(_call(_function("_run"), "FunestraSetup"))

        assert given["locked"] == "True"
        assert given["sound_is_the_rooms"] == "True"
        assert given["tiles"] == "True"
        assert given["audible"] == "not audio_muted(args)"

    def test_the_files_fun_time_named_are_read_whole_off_the_command_line(self):
        given = _keywords(_call(_function("_run"), "FunestraSetup"))

        assert given["channels"] == "MainChannels.from_args(args)"

    def test_kino_runs_on_it_with_the_library_and_the_memory(self):
        given = _keywords(_call(_function("_run"), "FunestraSetup"))

        assert given["users"] == (
            "_users(args, kino=kino_on(args, source=source, memory=memory), zoom=zoom)")

    def test_every_video_but_a_vr_one_or_a_vr_flick_is_zoomed_past_the_black_margins_drawn_into_it(self):
        run = _function("_run")
        assigned = [n for n in ast.walk(run) if isinstance(n, ast.Assign)
                    and [_said(t) for t in n.targets] == ["zoom"]]

        assert [_said(a.value) for a in assigned] == [
            "zoom_leaving_vr_alone(the_computers_library(), [*args.vr_folder, *args.genau_vr_folders])"]
        assert _keywords(_call(run, "FunestraSetup"))["zoom"] == "zoom"

    def test_the_loop_is_the_shared_one_and_deals_the_windows_input(self):
        call = _call(_function("_run"), "run_the_window")

        assert [_said(a) for a in call.args] == ["pygame", "funestra", "Input(funestra).deal"]

    def test_the_library_is_read_under_the_loading_screen_of_the_window_already_open(self):
        run = _function("_run")

        assert _call(run, "_open_window").lineno < _call(run, "library_source").lineno
        assert _keywords(_call(run, "library_source"))["on_progress"] == "loading.update"


class TestGenauRunsOnItToo:
    def test_it_is_built_from_the_flags_fun_time_passes(self):
        given = _keywords(_call(_function("_genau"), "Genau"))
        listed = _call(_function("_genau"), "LibraryFlicks")
        flicks = _keywords(listed)
        outputs = _keywords(_call(_function("_genau"), "GenauOutputs"))
        channels = _keywords(_call(_function("_genau"), "GenauChannels"))

        assert [_said(arg) for arg in listed.args] == ["args.genau_folders"]
        assert given["settings"] == "GenauSettings.read(args.config)"
        assert outputs["notifier"] == "GenauNotifier(args.notify_host, args.notify_port)"
        assert outputs["tcode_sink"] == "Osr2Sender(ROBOT_HAND, port=args.osr2_port)"
        assert outputs["messages"] == "MessageWriter(args.notice)"
        assert flicks["favorites"] == "args.genau_favorites"
        assert flicks["gallery"] == "the_librarys_gallery()"
        assert flicks["geometries"] == "geometries_from(args.genau_geometries)"
        assert channels == {"command": "args.genau_command_file", "paused": "args.genau_paused_file",
                            "status": "args.genau_status_file", "drive": "args.drive"}

    def test_genau_plays_zoomed_as_kino_does(self):
        given = _keywords(_call(_function("_genau"), "Genau"))

        assert given["seams"] == "seams_that_zoom(zoom)"

    def test_a_launch_naming_no_genau_files_runs_kino_alone(self):
        users = app._users(SimpleNamespace(genau_command_file=None), kino="kino", zoom=ZOOMS_NOTHING)

        assert users == {"kino": "kino"}

    def test_a_launch_naming_them_puts_genau_beside_kino(self):
        args = SimpleNamespace(
            genau_command_file=Path("C:/example/state/genau_cmd.txt"),
            genau_paused_file=Path("C:/example/state/genau_paused.txt"),
            genau_status_file=Path("C:/example/state/genau_status.txt"),
            drive=Path("C:/example/state/genau_drive.txt"),
            notice=None,
        )

        users = app._users(args, kino="kino", zoom=ZOOMS_NOTHING)

        assert list(users) == ["kino", "genau"]
        assert callable(users["genau"])

    def test_the_process_plays_ahead_of_background_work_from_before_the_window_opens(self):
        (ahead,) = [node for node in ast.walk(_function("main")) if isinstance(node, ast.With)
                    and _said(node.items[0].context_expr) == "ahead_on_the_processor()"]

        assert _call(ahead, "_run")


class TestAWindowFunTimeResizes:
    def test_the_window_takes_the_size_fun_time_gives_it_from_outside(self):
        assert _said(_call(_function("_open_window"), "take_outside_resizes").args[0]) == "pygame"


class TestAWindowFunTimeShows:
    def _flags_it_opens_with(self, monkeypatch, *, hidden: bool) -> int:
        opened = []
        stand_in = SimpleNamespace(
            init=lambda: None, NOFRAME=0x20, HIDDEN=0x80,
            display=SimpleNamespace(
                set_mode=lambda size, flags: opened.append(flags),
                set_caption=lambda _title: None,
                get_wm_info=lambda: {"window": 7}))
        monkeypatch.setattr(app, "pygame", stand_in)
        for name in ("before_the_window_exists", "replace_pygames_logo_with",
                     "take_outside_resizes", "wear_the_sessions_taskbar_button"):
            monkeypatch.setattr(app, name, lambda *_args, **_kwargs: None)

        app._open_window(SimpleNamespace(x=None, y=None, width=10, height=10, icon=None,
                                         taskbar_identity="", hidden=hidden))
        return opened[0]

    def test_a_window_fun_time_will_show_opens_where_nobody_sees_it(self, monkeypatch):
        assert self._flags_it_opens_with(monkeypatch, hidden=True) == 0x20 | 0x80

    def test_a_window_nobody_will_show_opens_in_view(self, monkeypatch):
        assert self._flags_it_opens_with(monkeypatch, hidden=False) == 0x20


class TestTheWindowsIcon:
    def test_the_icon_is_worn_before_sdl_makes_the_window(self):
        opening = _function("_open_window")

        assert _call(opening, "replace_pygames_logo_with").lineno < _call(opening, "pygame.display.set_mode").lineno


class TestTheTaskbarButton:
    def test_the_window_wears_the_sessions_button_once_sdl_has_made_it(self):
        opening = _function("_open_window")
        worn = _call(opening, "wear_the_sessions_taskbar_button")

        assert [_said(a) for a in worn.args] == [
            "pygame.display.get_wm_info()['window']", "args.taskbar_identity"]
        assert _call(opening, "pygame.display.set_mode").lineno < worn.lineno


class TestWhenSomethingCosmeticFails:
    def test_an_icon_it_cannot_read_is_said_rather_than_swallowed(self, tmp_path, caplog):
        not_an_icon = tmp_path / "icon.ico"
        not_an_icon.write_text("this is not an icon", encoding="utf-8")
        worn = []

        with caplog.at_level(logging.DEBUG, logger="funestra.program.window"):
            replace_pygames_logo_with(
                SimpleNamespace(display=SimpleNamespace(set_icon=worn.append)), not_an_icon)

        assert worn == []
        assert "icon" in caplog.records[0].getMessage().lower()


class TestWhichConfigTheFlagsAreReadAgainst:
    def _main(self, monkeypatch, argv):
        landed = []
        monkeypatch.setattr(app, "_run", lambda args: landed.append(args) or 0)
        app.main(argv)
        return landed[0]

    def test_a_named_config_supplies_the_defaults(self, tmp_path, monkeypatch):
        config = tmp_path / "fun_time_config.json"
        config.write_text('{"main_player": {"metadata_dir": "C:/example/metadata"}}', encoding="utf-8")

        args = self._main(monkeypatch, ["--config", str(config)])

        assert args.metadata_dir == Path("C:/example/metadata")

    def test_a_flag_still_beats_the_config_it_named(self, tmp_path, monkeypatch):
        config = tmp_path / "fun_time_config.json"
        config.write_text('{"main_player": {"metadata_dir": "C:/example/metadata"}}', encoding="utf-8")

        args = self._main(
            monkeypatch, ["--config", str(config), "--metadata-dir", "C:/example/elsewhere"])

        assert args.metadata_dir == Path("C:/example/elsewhere")
