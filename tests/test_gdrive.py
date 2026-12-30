"""The Google Drive source, with a made-up Drive: rclone and ffprobe are never run."""
import json
import shutil
import subprocess

import pytest

import gdrive
import sync


@pytest.fixture
def drive(monkeypatch):
    """A fake Drive folder: {"files": [...]}; records every download."""
    state = {"files": [], "downloads": [], "calls": []}

    def rclone(*args, timeout):
        state["calls"].append(args)
        if args[0] == "lsjson":
            return json.dumps(state["files"])
        if args[:2] == ("backend", "copyid"):
            state["downloads"].append(args[3])
            with open(args[4], "wb") as fh:
                fh.write(b"audio " + args[3].encode())
            return ""
        raise AssertionError(f"unexpected rclone call: {args}")

    monkeypatch.setenv("GDRIVE_FOLDER_ID", "folder123")
    monkeypatch.delenv("GDRIVE_DEVICE", raising=False)
    monkeypatch.setattr(gdrive, "_rclone", rclone)
    monkeypatch.setattr(gdrive, "probe", lambda path: ("2026-03-04T08:15:00.000000Z", 61_000))
    return state


def drive_file(file_id, path, md5):
    return {"ID": file_id, "Name": path.split("/")[-1], "Path": path, "Size": 9,
            "ModTime": "2026-05-06T07:08:09.000Z", "Hashes": {"md5": md5}}


def test_off_without_a_folder_id(library, monkeypatch):
    monkeypatch.delenv("GDRIVE_FOLDER_ID", raising=False)
    monkeypatch.setattr(gdrive, "_rclone", lambda *a, **k: pytest.fail("rclone was called"))
    manifest = {}
    assert sync.fetch_gdrive(manifest) == 0 and manifest == {}


def test_new_file_is_imported_once(library, drive):
    drive["files"] = [drive_file("AAA111", "Recording.m4a", "m1"), drive_file("DOC", "notes.pdf", "m9")]
    manifest = {}
    assert sync.fetch_gdrive(manifest) == 1
    entry = manifest["gdrive-AAA111"]
    assert entry["origin"] == "gdrive" and entry["device"] == "phone"
    assert entry["gdrive_id"] == "AAA111" and entry["md5"] == "m1"
    assert entry["duration_ms"] == 61_000 and entry["start_utc"].startswith("2026-03-04T08:15:00")
    assert entry["audio"].endswith(".m4a") and (library / entry["audio"]).read_bytes() == b"audio AAA111"
    assert "source" not in entry  # so the normal passes transcribe it
    assert [p.name for p in (library / "audio").iterdir()] == [entry["audio"].split("/")[1]]
    # The saved manifest is enough to skip it next time.
    assert sync.fetch_gdrive(sync.load_manifest()) == 0
    assert drive["downloads"] == ["AAA111"]


def test_same_names_are_separate_recordings(library, drive):
    drive["files"] = [drive_file("AAA111", "Recording.m4a", "m1"), drive_file("BBB222", "Recording.m4a", "m2")]
    manifest = {}
    assert sync.fetch_gdrive(manifest) == 2
    assert len({e["audio"] for e in manifest.values()}) == 2


def test_same_audio_under_another_id_is_not_imported_twice(library, drive):
    drive["files"] = [drive_file("AAA111", "Recording.m4a", "m1")]
    manifest = {}
    sync.fetch_gdrive(manifest)
    drive["files"].append(drive_file("CCC333", "Recording (1).m4a", "m1"))
    assert sync.fetch_gdrive(manifest) == 0
    assert sync.fetch_gdrive(manifest) == 0
    assert list(manifest) == ["gdrive-AAA111"] and manifest["gdrive-AAA111"]["gdrive_same"] == ["CCC333"]
    assert drive["downloads"] == ["AAA111"]


def test_subfolder_names_the_device(library, drive, monkeypatch):
    drive["files"] = [drive_file("WWW444", "Watch/New Recording 3.m4a", "m4")]
    manifest = {}
    sync.fetch_gdrive(manifest)
    assert manifest["gdrive-WWW444"]["device"] == "watch"
    monkeypatch.setenv("GDRIVE_DEVICE", "iPhone")
    assert gdrive.device_of("Recording.m4a") == "iphone"


def test_watch_voice_memo_is_told_by_its_encoder_tag(monkeypatch, tmp_path):
    monkeypatch.delenv("GDRIVE_DEVICE", raising=False)
    audio = tmp_path / "a.m4a"
    monkeypatch.setattr(gdrive, "encoder_of", lambda path: "com.apple.VoiceMemos (Watch Version 27.2 (Build 1))")
    assert gdrive.device_of("Recording.m4a", audio) == "watch"
    assert gdrive.device_of("Folder/Recording.m4a", audio) == "folder"  # a subfolder wins
    monkeypatch.setattr(gdrive, "encoder_of", lambda path: "com.apple.VoiceMemos (iPhone Version 27.2)")
    assert gdrive.device_of("Recording.m4a", audio) == "phone"
    monkeypatch.setattr(gdrive, "encoder_of", lambda path: "")
    assert gdrive.device_of("Recording.m4a", audio) == "phone"


def test_drive_is_only_listed_and_downloaded(library, drive):
    drive["files"] = [drive_file("AAA111", "Recording.m4a", "m1")]
    sync.fetch_gdrive({})
    assert {call[0] if call[0] != "backend" else call[1] for call in drive["calls"]} == {"lsjson", "copyid"}


def test_failed_download_leaves_nothing_behind(library, drive, monkeypatch):
    drive["files"] = [drive_file("AAA111", "Recording.m4a", "m1")]

    def broken(file_id, dest):
        dest.write_bytes(b"half")
        raise gdrive.DriveError("network down")

    monkeypatch.setattr(gdrive, "download", broken)
    manifest = {}
    with pytest.raises(gdrive.DriveError):
        sync.fetch_gdrive(manifest)
    assert manifest == {} and list((library / "audio").iterdir()) == []


def test_recording_time_falls_back_to_the_drive_time(library, drive, monkeypatch):
    monkeypatch.setattr(gdrive, "probe", lambda path: ("", 0))
    drive["files"] = [drive_file("AAA111", "Recording.m4a", "m1")]
    manifest = {}
    sync.fetch_gdrive(manifest)
    assert manifest["gdrive-AAA111"]["start_utc"].startswith("2026-05-06T07:08:09")


def test_recording_time_comes_from_the_name_before_the_drive_time(library, drive, monkeypatch):
    monkeypatch.setattr(gdrive, "probe", lambda path: ("", 0))
    drive["files"] = [drive_file("AAA111", "2026-04-05 16_23_09_1234567890.mp3", "m1")]
    manifest = {}
    sync.fetch_gdrive(manifest)
    entry = manifest["gdrive-AAA111"]
    assert entry["start_local"] == "2026-04-05 16:23"  # the name is local time
    assert entry["base"].startswith("2026-04-05_1623_")


def test_time_inside_the_file_beats_the_name(library, drive):
    drive["files"] = [drive_file("AAA111", "2026-04-05 16_23_09.mp3", "m1")]
    manifest = {}
    sync.fetch_gdrive(manifest)
    assert manifest["gdrive-AAA111"]["start_utc"].startswith("2026-03-04T08:15:00")


@pytest.mark.parametrize("name, expected", [
    ("2026-04-05 16_23_09_1234567890.mp3", "2026-04-05 16:23:09"),
    ("2026-04-05T16-23-09.m4a", "2026-04-05 16:23:09"),
    ("PXL_20260405_162309.mp4", "2026-04-05 16:23:09"),
    ("2026-04-05.m4a", None),
    ("2026-13-45 16_23_09.m4a", None),
    ("Recording 10.m4a", None),
    ("1234567890.mp3", None),
    ("Camera 1-04052026-103115-103124.mp4", None),
])
def test_time_in_name(name, expected):
    when = gdrive.time_in_name(name)
    assert (when and when.strftime("%Y-%m-%d %H:%M:%S")) == expected


def test_drive_recordings_join_the_passes_newest_first(library, drive):
    manifest = {
        "p": {"id": "p", "start_utc": "2026-09-01T00:00:00+00:00"},
        "gdrive-a": {"id": "gdrive-a", "origin": "gdrive", "start_utc": "2026-01-01T00:00:00+00:00"},
        "gdrive-b": {"id": "gdrive-b", "origin": "gdrive", "start_utc": "2026-02-01T00:00:00+00:00"},
    }
    assert sync.gdrive_recordings(manifest) == [{"id": "gdrive-b"}, {"id": "gdrive-a"}]
    assert sync.gdrive_recordings(manifest, 1) == [{"id": "gdrive-b"}]


def test_untitled_drive_recording_gets_a_hint_title(library):
    entry = {"id": "gdrive-AAA111", "base": "b", "name": "Recording", "origin": "gdrive",
             "device": "phone", "gdrive_id": "AAA111", "source": "whisper"}
    sync.write_transcript(entry, [{"s": 0, "e": 1, "sp": "", "t": "buy milk"}], "")
    sync.add_title_hints({entry["id"]: entry})
    assert entry["title"] == "No summary · buy milk"
    text = (library / entry["transcript"]).read_text(encoding="utf-8")
    assert "Google Drive (phone), file id AAA111" in text and "Plaud id" not in text


# ----------------------------------------------------------------------------- videos
@pytest.fixture
def video(monkeypatch):
    """Files named *.mov are videos with AAC sound; ffmpeg is replaced by a recorder."""
    state = {"kinds": {}, "extracted": []}

    def kind_of(path):
        for marker, kind in state["kinds"].items():
            if marker in path.name:
                return kind
        return ("video", "aac") if path.suffix == ".mov" else ("audio", "")

    def extract_audio(src, dest, codec=""):
        state["extracted"].append((src.name, dest.suffix, codec))
        dest.write_bytes(b"sound of " + src.read_bytes())

    monkeypatch.setattr(gdrive, "kind_of", kind_of)
    monkeypatch.setattr(gdrive, "extract_audio", extract_audio)
    return state


def test_video_files_are_listed(drive):
    drive["files"] = [drive_file("V1", "Clip.MOV", "v1"), drive_file("V2", "talk.mkv", "v2"),
                      drive_file("A1", "memo.m4a", "a1"), drive_file("X", "slides.pdf", "x")]
    assert [f["id"] for f in gdrive.list_files()] == ["V1", "V2", "A1"]


def test_video_keeps_only_its_sound(library, drive, video):
    drive["files"] = [drive_file("VID111", "Screen Recording.mov", "v1")]
    manifest = {}
    assert sync.fetch_gdrive(manifest) == 1
    entry = manifest["gdrive-VID111"]
    assert entry["video"] is True and entry["origin"] == "gdrive" and entry["md5"] == "v1"
    assert entry["audio"].endswith(".m4a")
    assert (library / entry["audio"]).read_bytes() == b"sound of audio VID111"
    assert video["extracted"] == [(".gdrive-VID111.mov", ".m4a", "aac")]
    # The video itself and the working files are gone.
    assert [p.name for p in (library / "audio").iterdir()] == [entry["audio"].split("/")[1]]
    assert "source" not in entry  # so the normal passes transcribe it
    assert sync.fetch_gdrive(sync.load_manifest()) == 0 and drive["downloads"] == ["VID111"]


def test_audio_files_are_not_marked_as_video(library, drive, video):
    drive["files"] = [drive_file("AAA111", "Recording.m4a", "m1")]
    manifest = {}
    sync.fetch_gdrive(manifest)
    assert "video" not in manifest["gdrive-AAA111"] and video["extracted"] == []


def test_mp4_with_pictures_is_a_video(library, drive, video):
    video["kinds"]["MP4VID"] = ("video", "opus")
    drive["files"] = [drive_file("MP4VID", "call.mp4", "v2")]
    manifest = {}
    sync.fetch_gdrive(manifest)
    assert manifest["gdrive-MP4VID"]["video"] is True and manifest["gdrive-MP4VID"]["audio"].endswith(".m4a")
    assert video["extracted"] == [(".gdrive-MP4VID.mp4", ".m4a", "opus")]


def test_silent_video_is_skipped_once_and_later_files_still_import(library, drive, video):
    video["kinds"]["MUTE"] = ("silent", "")
    drive["files"] = [drive_file("MUTE", "timelapse.mov", "v3"), drive_file("AAA111", "Recording.m4a", "m1")]
    manifest = {}
    assert sync.fetch_gdrive(manifest) == 1 and list(manifest) == ["gdrive-AAA111"]
    assert gdrive.skipped(library / "data") == {"MUTE": "the video has no sound"}
    assert list((library / "audio").iterdir()) == [library / manifest["gdrive-AAA111"]["audio"]]
    assert sync.fetch_gdrive(manifest) == 0
    assert drive["downloads"] == ["MUTE", "AAA111"]  # not downloaded a second time


def test_unreadable_video_is_skipped_with_the_reason(library, drive, video, monkeypatch):
    def broken(src, dest, codec=""):
        dest.write_bytes(b"half")
        raise gdrive.DriveError("ffmpeg could not take the sound out of the video: moov atom not found")

    monkeypatch.setattr(gdrive, "extract_audio", broken)
    drive["files"] = [drive_file("BAD", "broken.mov", "v4")]
    manifest = {}
    assert sync.fetch_gdrive(manifest) == 0 and manifest == {}
    assert "moov atom" in gdrive.skipped(library / "data")["BAD"]
    assert list((library / "audio").iterdir()) == []


def test_video_is_shown_as_one(library):
    entry = {"id": "gdrive-V", "base": "b", "name": "Clip", "origin": "gdrive", "device": "phone",
             "gdrive_id": "V", "source": "whisper", "video": True}
    sync.write_transcript(entry, [{"s": 0, "e": 1, "sp": "", "t": "hello"}], "")
    assert "Google Drive (phone, video), file id V" in (library / entry["transcript"]).read_text(encoding="utf-8")
    import mcp_server
    assert mcp_server._brief(entry)["from_video"] is True
    assert mcp_server._brief({"id": "p"})["from_video"] is False


def test_extension_decides_when_the_file_cannot_be_read(tmp_path, monkeypatch):
    monkeypatch.setattr(gdrive, "_streams", lambda path: None)
    assert gdrive.kind_of(tmp_path / "a.mov") == ("video", "")
    assert gdrive.kind_of(tmp_path / "a.mp4") == ("audio", "")


def test_cover_art_is_not_a_video_track(tmp_path, monkeypatch):
    streams = [{"codec_type": "audio", "codec_name": "mp3"},
               {"codec_type": "video", "codec_name": "mjpeg", "disposition": {"attached_pic": 1}}]
    monkeypatch.setattr(gdrive, "_streams", lambda path: streams)
    assert gdrive.kind_of(tmp_path / "song.mp3") == ("audio", "mp3")
    streams[1]["disposition"]["attached_pic"] = 0
    assert gdrive.kind_of(tmp_path / "clip.mp4") == ("video", "mp3")
    monkeypatch.setattr(gdrive, "_streams", lambda path: [{"codec_type": "video", "codec_name": "h264"}])
    assert gdrive.kind_of(tmp_path / "mute.mp4") == ("silent", "")


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")
@pytest.mark.parametrize("codec, name", [("aac", "clip.mp4"), ("libmp3lame", "clip.mkv")])
def test_real_ffmpeg_takes_the_sound_out(tmp_path, codec, name):
    """A two-second made-up video (test pattern and a tone), through the real tools."""
    clip = tmp_path / name
    made = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=160x120:rate=10",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "mpeg4", "-c:a", codec,
         "-metadata", "creation_time=2026-03-04T08:15:00Z", "-shortest", str(clip)],
        capture_output=True, text=True)
    if made.returncode:
        pytest.skip("this ffmpeg build cannot make the sample: " + made.stderr[-200:])
    kind, found = gdrive.kind_of(clip)
    assert kind == "video" and found
    sound = tmp_path / "sound.m4a"
    gdrive.extract_audio(clip, sound, found)
    assert gdrive.kind_of(sound)[0] == "audio"
    created, duration_ms = gdrive.probe(sound)
    assert 1500 < duration_ms < 2600 and created.startswith("2026-03-04T08:15:00")
    assert [p.name for p in tmp_path.iterdir() if ".part" in p.name] == []
