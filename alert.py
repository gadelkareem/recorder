#!/usr/bin/env python3
"""Optional alert when runs keep failing: an HTTP POST to a webhook of your own, for example
a Home Assistant automation that notifies a phone. Called by loop.py after every run.

The message only names the kind of problem. Recording names, transcript text and error
details stay on this machine (see the log).

ALERT_WEBHOOK_URL    where to POST {"title", "message"} as JSON; empty = feature off
ALERT_AFTER_MINUTES  how long a problem must last before the first alert (default 30)

An alert is repeated once a day while the problem lasts, and one message says it is over.
"""
from __future__ import annotations

import json
import os
import time
import urllib.request
from pathlib import Path

STATE_FILE = "alert.json"
REPEAT_SECONDS = 24 * 3600
TIMEOUT = 10

PROBLEMS = {
    "plaud_login": "The Plaud login has expired. New Plaud recordings are not downloaded.",
    "drive_login": "The Google Drive login has expired. Sign in again.",
    "drive_upload": "Transcripts are not being copied to Google Drive.",
    "drive_import": "New audio files are not being fetched from Google Drive.",
    "run_failed": "The recorder's runs end with an error.",
}


def problem_of(code: int, lines: list[str]) -> str:
    """The kind of problem a finished run had, or "" when it went well."""
    if code == 0:
        return ""
    if code == 2:
        return "plaud_login"
    upload = [line for line in lines if line.startswith("Transcripts to Google Drive:")]
    fetch = [line for line in lines if line.startswith("Google Drive:")]
    if any("invalid_grant" in line for line in upload + fetch):
        return "drive_login"
    if upload:
        return "drive_upload"
    return "drive_import" if fetch else "run_failed"


def _load(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def _save(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state), encoding="utf-8")
    os.replace(tmp, path)


def send(title: str, message: str) -> None:
    request = urllib.request.Request(
        os.environ["ALERT_WEBHOOK_URL"].strip(),
        data=json.dumps({"title": title, "message": message}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=TIMEOUT):
        pass


def after_run(code: int, lines: list[str], data_dir: Path, now: float | None = None) -> str:
    """Note how the run went and send what is due. Returns a line for the log, or ""."""
    if not os.environ.get("ALERT_WEBHOOK_URL", "").strip():
        return ""
    now = time.time() if now is None else now
    wait = 60 * float(os.environ.get("ALERT_AFTER_MINUTES", "").strip() or 30)
    path = data_dir / STATE_FILE
    state = _load(path)  # {since, problem, sent}: kept on disk, so a restart does not alert again
    problem = problem_of(code, lines)
    if problem:
        state.setdefault("since", now)
        changed = state.get("problem") != problem
        state["problem"] = problem
        due = now - state["since"] >= wait and (
            changed or now - state.get("sent", 0) >= REPEAT_SECONDS)
        title, message = "Recorder problem", PROBLEMS[problem]
    else:
        due = bool(state.get("sent"))
        title, message = "Recorder is working again", "The last run finished without errors."
    result = ""
    if due:
        try:
            send(title, message)
        except (OSError, ValueError) as err:  # tried again after the next run
            _save(path, state)
            return f"Alert could not be sent: {type(err).__name__}"  # the address is a secret
        state["sent"] = now
        result = f"Alert sent: {title}"
    _save(path, state if problem else {})
    return result
