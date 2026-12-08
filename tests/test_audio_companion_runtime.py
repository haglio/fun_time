from __future__ import annotations

import threading
from pathlib import Path
from unittest.mock import Mock

import pytest
from app_support.file_channel import write_flag

from fun_time.audio_companion_runtime import AudioCompanionRuntime
from fun_time.audio_volume import read_volume, write_volume

_MADE: list[AudioCompanionRuntime] = []


def _runtime(**parts) -> AudioCompanionRuntime:
    runtime = AudioCompanionRuntime(**parts)
    _MADE.append(runtime)
    return runtime


@pytest.fixture(autouse=True)
def _stop_listening():
    yield
    while _MADE:
        _MADE.pop().close()


def test_process_iteration_applies_pause_command_on_socket_timeout(tmp_path: Path):
    sock = Mock()
    sock.recvfrom.side_effect = TimeoutError()
    controller = Mock()
    read_mode_active = Mock(return_value=False)
    read_paused_state = Mock(return_value=True)
    runtime = _runtime(
        sock=sock,
        controller=controller,
        mode_file=tmp_path / "mode.txt",
        read_mode_active=read_mode_active,
        paused_file=tmp_path / "paused.txt",
        read_paused_state=read_paused_state,
        volume_file=tmp_path / "volume.txt",
        read_volume=Mock(return_value=100),
    )

    runtime.process_iteration()

    controller.set_mode_active.assert_called_once_with(False)
    controller.set_manual_paused.assert_called_once_with(True)
    controller.handle_udp_line.assert_not_called()


def test_process_iteration_handles_udp_line_after_runtime_command(tmp_path: Path):
    sock = Mock()
    sock.recvfrom.return_value = (b"VISIBLE 1\n", ("127.0.0.1", 9999))
    controller = Mock()
    read_mode_active = Mock(return_value=True)
    read_paused_state = Mock(return_value=False)
    runtime = _runtime(
        sock=sock,
        controller=controller,
        mode_file=tmp_path / "mode.txt",
        read_mode_active=read_mode_active,
        paused_file=tmp_path / "paused.txt",
        read_paused_state=read_paused_state,
        volume_file=tmp_path / "volume.txt",
        read_volume=Mock(return_value=100),
    )

    runtime.process_iteration()

    controller.set_mode_active.assert_called_once_with(True)
    controller.set_manual_paused.assert_called_once_with(False)
    controller.handle_udp_line.assert_called_once_with("VISIBLE 1")


def test_a_restarted_companion_applies_the_published_level_on_its_first_pass(tmp_path: Path):
    sock = Mock()
    sock.recvfrom.side_effect = TimeoutError()
    controller = Mock()
    runtime = _runtime(
        sock=sock,
        controller=controller,
        mode_file=tmp_path / "mode.txt",
        read_mode_active=Mock(return_value=True),
        paused_file=tmp_path / "paused.txt",
        read_paused_state=Mock(return_value=False),
        volume_file=tmp_path / "volume.txt",
        read_volume=Mock(return_value=30),
    )

    runtime.process_iteration()

    controller.set_volume.assert_called_once_with(30)


class _TheTestIsOver(Exception):
    pass


def test_a_starting_companion_reads_its_files_before_anything_is_said_to_it(tmp_path: Path):
    sock = Mock()
    sock.recvfrom.side_effect = _TheTestIsOver()
    controller = Mock()
    runtime = _runtime(
        sock=sock,
        controller=controller,
        mode_file=tmp_path / "mode.txt",
        read_mode_active=Mock(return_value=True),
        paused_file=tmp_path / "paused.txt",
        read_paused_state=Mock(return_value=True),
        volume_file=tmp_path / "volume.txt",
        read_volume=Mock(return_value=30),
    )

    with pytest.raises(_TheTestIsOver):
        runtime.run_forever()

    controller.set_mode_active.assert_called_once_with(True)
    controller.set_manual_paused.assert_called_once_with(True)
    controller.set_volume.assert_called_once_with(30)


def test_close_closes_socket(tmp_path: Path):
    sock = Mock()
    runtime = _runtime(
        sock=sock,
        controller=Mock(),
        mode_file=tmp_path / "mode.txt",
        read_mode_active=Mock(return_value=False),
        paused_file=tmp_path / "paused.txt",
        read_paused_state=Mock(return_value=False),
        volume_file=tmp_path / "volume.txt",
        read_volume=Mock(return_value=100),
    )

    runtime.close()

    sock.close.assert_called_once_with()


def test_a_file_nobody_wrote_since_the_last_pass_is_not_read_again(tmp_path: Path):
    sock = Mock()
    sock.recvfrom.side_effect = TimeoutError()
    controller = Mock()
    read_paused_state = Mock(return_value=True)
    heard = threading.Event()
    runtime = _runtime(
        sock=sock,
        controller=controller,
        mode_file=tmp_path / "mode.txt",
        read_mode_active=Mock(return_value=True),
        paused_file=tmp_path / "paused.txt",
        read_paused_state=read_paused_state,
        volume_file=tmp_path / "volume.txt",
        read_volume=Mock(return_value=30),
        on_heard=heard.set,
    )
    runtime.process_iteration()
    runtime.process_iteration()
    read_before_the_pause = read_paused_state.call_count
    read_paused_state.return_value = False
    write_flag(tmp_path / "paused.txt", False)
    heard.wait()
    runtime.process_iteration()

    assert (read_before_the_pause, read_paused_state.call_count,
            controller.set_manual_paused.call_args_list[-1].args) == (1, 2, (False,))


def test_a_level_fun_time_writes_reaches_the_companion_when_it_is_written(tmp_path: Path):
    sock = Mock()
    sock.recvfrom.side_effect = TimeoutError()
    controller = Mock()
    heard = threading.Event()
    runtime = _runtime(
        sock=sock,
        controller=controller,
        mode_file=tmp_path / "mode.txt",
        read_mode_active=Mock(return_value=True),
        paused_file=tmp_path / "paused.txt",
        read_paused_state=Mock(return_value=False),
        volume_file=tmp_path / "volume.txt",
        read_volume=read_volume,
        on_heard=heard.set,
    )
    runtime.process_iteration()

    write_volume(tmp_path / "volume.txt", 40)
    heard.wait()
    runtime.process_iteration()

    assert controller.set_volume.call_args_list[-1].args == (40,)
