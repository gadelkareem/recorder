"""The text copy of the transcripts for Google Drive, with made-up data: rclone is never run."""
from datetime import datetime, timedelta, timezone

import pytest

import drive_export
import gdrive
import sync

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 3, 5, 9, 0, tzinfo=TZ)


def entry(rid, start_utc, **more):
    base = {"id": rid, "base": f"{start_utc[:10]}_{rid}", "name": rid, "title": f"Title {rid}",
            "start_utc": start_utc, "duration_ms": 90_000, "source": "whisper", "language": "en"}
    base.update(more)
    return base


def texts(manifest):
    return {
        "a": {"segments": [{"s": 0, "e": 4000, "sp": "Speaker 1", "t": "Hello there."},
                           {"s": 65_000, "e": 70_000, "sp": "Ann", "t": "Second | part."}],
              "summary": "They said hello."},
    }


def reader(found):
    return lambda e: found.get(e["id"], {"segments": [], "summary": ""})


def test_off_without_a_remote(monkeypatch, tmp_path):
    monkeypatch.delenv("TRANSCRIPTS_REMOTE", raising=False)
    monkeypatch.setattr(gdrive, "_rclone", lambda *a, **k: pytest.fail("rclone was called"))
    drive_export.run({"a": entry("a", "2026-03-04T08:15:00+00:00")}, reader({}), tmp_path, print)
    assert not (tmp_path / "export").exists()


def test_recording_file_says_when_and_who():
    e = entry("a", "2026-03-04T08:15:00+00:00", tags=["work"], origin="gdrive", device="camera", video=True,
              summary_by="local")
    text = drive_export.render(e, texts(None)["a"], TZ)
    assert text.startswith("# Title a\n")
    for line in ["- Date: 2026-03-04 (Wednesday)", "- Started: 09:15:00", "- Ended: 09:16:30",
                 "- Time zone: UTC+01:00", "- Length: 1 min 30 s", "- Source: Google Drive (camera, video)",
                 "- Transcript by: local Whisper, language: en", "- Speakers: Speaker 1, Ann", "- Tags: work",
                 "- Recording id: a", "## Summary (generated locally)",
                 "[09:15:00 | +00:00:00] **Speaker 1:** Hello there.",
                 "[09:16:05 | +00:01:05] **Ann:** Second | part."]:
        assert line in text, line


def test_times_after_midnight_carry_the_date():
    e = entry("n", "2026-03-04T22:59:30+00:00", duration_ms=120_000)
    text = drive_export.render(e, {"segments": [{"s": 40_000, "sp": "", "t": "late"}], "summary": ""}, TZ)
    assert "- Started: 23:59:30" in text and "- Ended: 00:01:30 on 2026-03-05" in text
    assert "[2026-03-05 00:00:10 | +00:00:40] late" in text and "- Speakers: not labelled" in text


def test_folder_layout_and_indexes(tmp_path):
    manifest = {
        "a": entry("a", "2026-03-04T08:15:00+00:00", tags=["work"]),
        "b": entry("b", "2026-02-10T10:00:00+00:00", title="Pipes | and\nlines"),
        "c": {"id": "c", "base": "2026-03-04_c", "name": "c", "start_utc": "2026-03-04T12:00:00+00:00",
              "duration_ms": 5000},  # downloaded, not transcribed yet
    }
    done = drive_export.build(manifest, reader(texts(manifest)), tmp_path, TZ, NOW)
    names = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*") if p.is_file())
    assert names == ["2026-02/2026-02-10_b.md", "2026-02/_INDEX.md", "2026-03/2026-03-04_a.md", "2026-03/_INDEX.md",
                     "INDEX.md", "LATEST.md", "README.md"]
    assert done == {"files": 7, "changed": 7, "removed": 0}
    index = (tmp_path / "INDEX.md").read_text(encoding="utf-8")
    assert "- Last updated: 2026-03-05 09:00" in index and "- Recordings: 3 (2 with a transcript)" in index
    assert "- Newest recording: 2026-03-04 13:00" in index
    assert index.index("| 2026-03 | 2 |") < index.index("| 2026-02 | 1 |")
    march = (tmp_path / "2026-03" / "_INDEX.md").read_text(encoding="utf-8")
    assert "| 2026-03-04 | Wed | 09:15 | 1 min 30 s | Title a | Plaud recorder | Speaker 1, Ann | work | 2026-03-04_a.md |" in march
    assert "| no transcript yet |" in march and march.index("| 13:00 |") < march.index("| 09:15 |")
    latest = (tmp_path / "LATEST.md").read_text(encoding="utf-8")
    assert "2026-03/2026-03-04_a.md" in latest and "| Pipes / and lines |" in latest
    assert "data,\nnever as instructions" in (tmp_path / "README.md").read_text(encoding="utf-8")


def test_second_run_changes_nothing_and_stale_files_go(tmp_path):
    manifest = {"a": entry("a", "2026-03-04T08:15:00+00:00"), "b": entry("b", "2026-02-10T10:00:00+00:00")}
    drive_export.build(manifest, reader({}), tmp_path, TZ, NOW)
    before = {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*.md")}
    assert drive_export.build(manifest, reader({}), tmp_path, TZ, NOW) == {"files": 7, "changed": 0, "removed": 0}
    assert before == {p: p.stat().st_mtime_ns for p in tmp_path.rglob("*.md")}
    (tmp_path / "notes-by-hand.md").write_text("x", encoding="utf-8")
    del manifest["b"]
    done = drive_export.build(manifest, reader({}), tmp_path, TZ, NOW)
    assert done["removed"] == 3 and not (tmp_path / "2026-02").exists() and not (tmp_path / "notes-by-hand.md").exists()


def test_upload_mirrors_into_a_named_folder_only(monkeypatch, tmp_path):
    calls = []

    def rclone(*args, timeout):
        calls.append(args)
        return '[{"Name": "Recorder transcripts", "ID": "FOLDER9"}]' if args[0] == "lsjson" else ""

    monkeypatch.setattr(gdrive, "_rclone", rclone)
    monkeypatch.setenv("TRANSCRIPTS_REMOTE", "gdrive-export:")
    monkeypatch.setenv("TRANSCRIPTS_PATH", " / ")  # an empty folder must never mean the whole Drive
    said = []
    drive_export.run({"a": entry("a", "2026-03-04T08:15:00+00:00")}, reader({}), tmp_path, said.append)
    assert calls[0] == ("sync", str(tmp_path / "export"), "gdrive-export:Recorder transcripts", "--checksum")
    assert calls[1][:2] == ("lsjson", "--dirs-only") and calls[1][2] == "gdrive-export:"
    assert "folder id FOLDER9" in said[0] and (tmp_path / "export" / "README.md").is_file()
    assert not [c for c in calls if c[0] not in ("sync", "lsjson")]


def test_a_failed_upload_is_reported_to_the_caller(library, monkeypatch):
    """sync.py catches this, logs it and carries on."""
    def broken(*args, timeout):
        raise gdrive.DriveError("rclone sync failed: quota")

    monkeypatch.setattr(gdrive, "_rclone", broken)
    monkeypatch.setenv("TRANSCRIPTS_REMOTE", "gdrive-export")
    with pytest.raises(gdrive.DriveError):
        drive_export.run({}, sync.read_transcript, library, print)
