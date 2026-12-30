"""Alerts after failed runs: nothing is really sent."""
import json

import pytest

import alert

BROKEN = ["Transcripts to Google Drive: rclone sync failed: quota", "  - 2026-01-02_0304_Private-name: boom"]
MINUTE, DAY = 60, 24 * 3600
T0 = 1_800_000_000


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setenv("ALERT_WEBHOOK_URL", "http://alert.invalid/secret-id")
    monkeypatch.delenv("ALERT_AFTER_MINUTES", raising=False)
    monkeypatch.setattr(alert, "send", lambda title, message: out.append((title, message)))
    return out


@pytest.mark.parametrize("code, lines, expected", [
    (0, BROKEN, ""),
    (2, [], "plaud_login"),
    (1, ["Transcripts to Google Drive: x invalid_grant: maybe token expired?"], "drive_login"),
    (1, ["Google Drive: rclone lsjson failed: invalid_grant"], "drive_login"),
    (1, BROKEN, "drive_upload"),
    (1, ["Google Drive: rclone lsjson timed out"], "drive_import"),
    (1, ["Transcripts in Google Drive: 5 file(s)"], "run_failed"),
    (-9, [], "run_failed"),
])
def test_problem_of(code, lines, expected):
    assert alert.problem_of(code, lines) == expected


def test_off_without_an_address(tmp_path, monkeypatch):
    monkeypatch.delenv("ALERT_WEBHOOK_URL", raising=False)
    monkeypatch.setattr(alert, "send", lambda *a: pytest.fail("sent"))
    assert alert.after_run(1, BROKEN, tmp_path) == "" and not list(tmp_path.iterdir())


def test_short_problem_is_silent(sent, tmp_path):
    alert.after_run(1, BROKEN, tmp_path, T0)
    alert.after_run(1, BROKEN, tmp_path, T0 + 10 * MINUTE)
    alert.after_run(0, [], tmp_path, T0 + 12 * MINUTE)
    alert.after_run(1, BROKEN, tmp_path, T0 + 40 * MINUTE)  # a new problem: the clock starts again
    assert sent == []


def test_lasting_problem_alerts_once_a_day_then_says_it_is_over(sent, tmp_path):
    for minutes in (0, 29, 30, 32, 600):
        alert.after_run(1, BROKEN, tmp_path, T0 + minutes * MINUTE)
    assert sent == [("Recorder problem", alert.PROBLEMS["drive_upload"])]
    alert.after_run(1, BROKEN, tmp_path, T0 + 31 * MINUTE + DAY)
    assert len(sent) == 2
    for minutes in (40, 42):
        alert.after_run(0, [], tmp_path, T0 + minutes * MINUTE + DAY)
    assert [title for title, _ in sent[2:]] == ["Recorder is working again"]


def test_message_never_holds_a_recording_name(sent, tmp_path):
    alert.after_run(1, BROKEN, tmp_path, T0)
    alert.after_run(1, BROKEN, tmp_path, T0 + DAY)
    assert sent and "Private" not in json.dumps(sent)


def test_unsent_alert_is_tried_again_and_the_address_is_not_logged(sent, tmp_path, monkeypatch):
    def down(*_):
        raise OSError("http://alert.invalid/secret-id refused")

    alert.after_run(1, BROKEN, tmp_path, T0)
    with monkeypatch.context() as patch:
        patch.setattr(alert, "send", down)
        note = alert.after_run(1, BROKEN, tmp_path, T0 + 30 * MINUTE)
    assert "could not be sent" in note and "secret" not in note
    alert.after_run(1, BROKEN, tmp_path, T0 + 32 * MINUTE)
    assert len(sent) == 1
