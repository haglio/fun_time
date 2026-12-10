from __future__ import annotations

import contextlib
import json
import logging
import subprocess
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from app_support.claude_sessions import CommandFailed, background_sessions, run_command
from app_support.file_channel import write_whole
from app_support.main_verifier_record import shipped_again
from app_support.subprocess_utils import hidden_subprocess_kwargs

FIX_NOTICES_NAME = "main_verifier_fix_notices.json"
FIX_RESTARTS_NAME = "main_verifier_fix_restarts.json"
FIX_REFUSALS_NAME = "main_verifier_fix_refusals.json"
CLAUDE_TRANSCRIPTS = Path.home() / ".claude" / "projects"
CARRY_ON = ("Your last turn ended on an error from the Claude service, not on anything you did. "
            "Carry on with the work you were given.")
RESTARTS = 3
_SETTLED = frozenset({"blocked", "done", "failed"})
_WAITS_FOR = {"input needed": "answer", "permission prompt": "permission"}
_log = logging.getLogger("main_verifier")


@dataclass(frozen=True)
class FixNotice:
    session: str
    resume: str
    cwd: str
    state: str
    title: str
    body: str


@dataclass(frozen=True)
class FixSessionSteps:
    start_again: list[dict]
    messages: list[FixNotice]


def _fix_sessions(incidents: Sequence[dict], sessions: Sequence[dict]) -> Iterator[tuple[dict, dict]]:
    by_id = {session["id"]: session for session in sessions if "id" in session}
    changes_shipped_again = shipped_again(incidents)
    for incident in incidents:
        session = by_id.get(incident.get("fix_session"))
        if session and not (incident.get("taken_back_by")
                            and incident.get("pull_request") in changes_shipped_again):
            yield incident, session


def _restarts_used_up(restarts: Mapping[str, int], session_id: str) -> bool:
    return restarts.get(session_id, 0) >= RESTARTS


def fix_session_steps(incidents: Sequence[dict], sessions: Sequence[dict], told: Mapping[str, str],
                      restarts: Mapping[str, int], died: Callable[[dict], bool]) -> FixSessionSteps:
    start_again, messages = [], []
    for incident, session in _fix_sessions(incidents, sessions):
        state, session_id = session.get("state"), session["id"]
        if state not in _SETTLED or told.get(session_id) == state:
            continue
        name = session.get("name") or f"The fix for #{incident.get('pull_request')}"
        if state == "done":
            title, body = f"{name} finished", "Click to open it in Claude Desktop and read what it did."
        elif state == "blocked" and (session.get("waitingFor") or not died(session)):
            title = f"{name} is waiting for you"
            body = (f"It needs your {_WAITS_FOR.get(session.get('waitingFor'), 'answer')}. "
                    "Click to open it in Claude Desktop.")
        elif session_id not in told and not _restarts_used_up(restarts, session_id):
            start_again.append(session)
            continue
        else:
            title = f"{name} stopped on an error"
            body = ("It stopped on an error from the Claude service. Click to open it in Claude Desktop "
                    "and tell it to carry on.")
        messages.append(FixNotice(session_id, session.get("sessionId", session_id), session.get("cwd", ""), state,
                                 title, body))
    return FixSessionSteps(start_again, messages)


def died_on_a_service_error(transcripts: Path, session: dict) -> bool:
    kept = next(transcripts.glob(f"*/{session.get('sessionId')}.jsonl"), None)
    if kept is None:
        return False
    last_said = {}
    for line in kept.read_text(encoding="utf-8", errors="replace").splitlines():
        with contextlib.suppress(ValueError):
            if (record := json.loads(line)).get("type") == "assistant":
                last_said = record
    return bool(last_said.get("isApiErrorMessage"))


def _start_notice(flashed: FixNotice) -> None:
    subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")), "-m", "tests.integration.fix_session_notice",
                      flashed.session, flashed.resume, flashed.cwd, flashed.title, flashed.body],
                     cwd=Path(__file__).resolve().parents[2], **hidden_subprocess_kwargs())


def _why_not_started_again(claude: str, session: dict, shell) -> str | None:
    try:
        shell([claude, "auth", "status"])
        shell([claude, "--bg", "--resume", session["sessionId"], CARRY_ON], cwd=Path(session["cwd"]))
    except CommandFailed as why:
        return str(why)
    return None


def _kept(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def given_up_on(state: Path) -> set[str]:
    restarts = _kept(state / FIX_RESTARTS_NAME)
    return set(_kept(state / FIX_REFUSALS_NAME)) | {session for session in restarts if _restarts_used_up(restarts, session)}


def _start_again(refusals_path: Path, sessions: Sequence[dict], claude: str, shell) -> list[str]:
    refusals, started_again = _kept(refusals_path), []
    before = dict(refusals)
    for session in sessions:
        why = _why_not_started_again(claude, session, shell)
        if why is None:
            started_again.append(session["id"])
            refusals.pop(session["id"], None)
        elif refusals.get(session["id"]) != why:
            _log.info("could not start fix session %s again: %s", session["id"], why)
            refusals[session["id"]] = why
    if refusals != before:
        write_whole(refusals_path, json.dumps(refusals, indent=1))
    return started_again


@dataclass(frozen=True)
class FixSessionHands:
    shell: Callable = run_command
    start: Callable[[FixNotice], None] = _start_notice
    transcripts: Path = CLAUDE_TRANSCRIPTS


def look_after_fix_sessions(state: Path, incidents: Sequence[dict], claude: str,
                            hands: FixSessionHands | None = None) -> None:
    hands = hands or FixSessionHands()
    shell, start, transcripts = hands.shell, hands.start, hands.transcripts
    told_path, restarts_path = state / FIX_NOTICES_NAME, state / FIX_RESTARTS_NAME
    told, restarts = _kept(told_path), _kept(restarts_path)
    steps = fix_session_steps(incidents, background_sessions(claude, shell), told, restarts,
                              lambda session: died_on_a_service_error(transcripts, session))
    started_again = _start_again(state / FIX_REFUSALS_NAME, steps.start_again, claude, shell)
    for session_id in started_again:
        restarts[session_id] = restarts.get(session_id, 0) + 1
    if started_again:
        write_whole(restarts_path, json.dumps(restarts, indent=1))
    for flashed in steps.messages:
        start(flashed)
        told[flashed.session] = flashed.state
    if steps.messages:
        write_whole(told_path, json.dumps(told, indent=1))
