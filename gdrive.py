#!/usr/bin/env python3
"""Optional second source: audio and video files in a Google Drive folder (phone or watch
voice recordings, screen or camera recordings, for example). New files are downloaded into
the library and then handled exactly like a Plaud recording that has no Plaud transcript:
local Whisper, speaker labels, title, summary and tags.

Of a video only the sound is kept: ffmpeg copies the audio track out (or converts it to
AAC) and the downloaded video is deleted, so the library stays small. A video without
sound, or one ffmpeg cannot read, is skipped and not downloaded again.

Off unless GDRIVE_FOLDER_ID is set. The download is done by rclone (https://rclone.org),
which must have a Google Drive remote; make it with the read-only scope
(`drive.readonly`) so nothing in Drive can be changed. This module only lists and
downloads: it never writes to, renames or deletes anything in Drive.

GDRIVE_FOLDER_ID   the folder's id (the last part of its URL); empty = feature off
GDRIVE_REMOTE      name of the rclone remote (default "gdrive")
GDRIVE_DEVICE      label for files in the folder itself (default "phone"); files in a
                   subfolder are labelled with the subfolder's name ("watch", ...)
RCLONE_CONFIG      rclone's own setting: where its config file is

Files are told apart by their Drive file id, and by MD5 as a second check, so a file is
imported once even if it is renamed, moved, or uploaded again.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

AUDIO_EXTENSIONS = {".m4a", ".mp3", ".wav", ".aac", ".ogg", ".opus", ".flac", ".mp4", ".caf", ".amr", ".3gp", ".wma", ".qta"}
# Always video. ".mp4" and ".3gp" can be either, so those are decided by looking inside the file.
VIDEO_EXTENSIONS = {".mov", ".m4v", ".mkv", ".webm", ".avi", ".wmv", ".mpg", ".mpeg", ".mts", ".m2ts", ".flv", ".3g2"}
MEDIA_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS
# Audio codecs that can be copied into an .m4a file as they are; anything else is converted to AAC.
M4A_CODECS = {"aac", "alac"}
SKIPPED_FILE = "gdrive_skipped.json"
EXTRACT_TIMEOUT = 3600
ID_PREFIX = "gdrive-"
LIST_TIMEOUT = 300
DOWNLOAD_TIMEOUT = 3600


class DriveError(Exception):
    pass


def folder_id() -> str:
    return os.environ.get("GDRIVE_FOLDER_ID", "").strip()


def enabled() -> bool:
    return bool(folder_id())


def _remote() -> str:
    return (os.environ.get("GDRIVE_REMOTE", "").strip() or "gdrive").rstrip(":") + ":"


def _rclone(*args: str, timeout: int) -> str:
    exe = shutil.which("rclone")
    if not exe:
        raise DriveError("rclone is not installed (it is in environment.yml; update the conda environment)")
    try:
        done = subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise DriveError(f"rclone {args[0]} timed out after {timeout}s") from None
    if done.returncode:
        lines = [line for line in done.stderr.strip().splitlines() if line.strip()]
        raise DriveError(f"rclone {args[0]} failed: {lines[-1] if lines else 'no message'}")
    return done.stdout


def list_files() -> list[dict]:
    """Audio and video files in the folder and its subfolders: {id, name, path, size, md5, modified}."""
    out = _rclone("lsjson", "--recursive", "--files-only", "--hash", "--fast-list",
                  "--drive-root-folder-id", folder_id(), _remote(), timeout=LIST_TIMEOUT)
    files = []
    for item in json.loads(out or "[]"):
        if not item.get("ID") or Path(item.get("Name") or "").suffix.lower() not in MEDIA_EXTENSIONS:
            continue
        files.append({
            "id": item["ID"],
            "name": item["Name"],
            "path": item.get("Path") or item["Name"],
            "size": item.get("Size") or 0,
            "md5": ((item.get("Hashes") or {}).get("md5") or "").lower(),
            "modified": item.get("ModTime") or "",
        })
    return files


def download(file_id: str, dest: Path) -> None:
    """Download one file by its Drive id (names can repeat in Drive, ids cannot)."""
    part = dest.with_name(dest.name + ".part")
    part.unlink(missing_ok=True)
    try:
        _rclone("backend", "copyid", _remote(), file_id, str(part), timeout=DOWNLOAD_TIMEOUT)
        if not part.is_file() or not part.stat().st_size:
            raise DriveError("the download is empty")
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


def _streams(path: Path) -> list[dict] | None:
    """The file's streams as ffprobe lists them; None when ffprobe is missing or cannot read it."""
    exe = shutil.which("ffprobe")
    if not exe:
        return None
    try:
        done = subprocess.run(
            [exe, "-v", "error", "-show_entries", "stream=codec_type,codec_name:stream_disposition=attached_pic",
             "-of", "json", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        streams = json.loads(done.stdout or "{}").get("streams")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return streams if done.returncode == 0 and isinstance(streams, list) and streams else None


def kind_of(path: Path) -> tuple[str, str]:
    """("audio" | "video" | "silent", codec of the first audio track or "").

    "video" is a file with moving pictures and sound, "silent" one with pictures only.
    Cover art in a music or voice-memo file is not a video track. When the file cannot be
    looked into, the file extension decides.
    """
    streams = _streams(path)
    if streams is None:
        return ("video" if path.suffix.lower() in VIDEO_EXTENSIONS else "audio"), ""
    codec = next((str(s.get("codec_name") or "") for s in streams if s.get("codec_type") == "audio"), None)
    pictures = any(s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")
                   for s in streams)
    if not pictures:
        return "audio", codec or ""
    return ("video", codec) if codec is not None else ("silent", "")


def extract_audio(video: Path, dest: Path, codec: str = "") -> None:
    """Write the video's first audio track to `dest` (an .m4a file), keeping the file's
    own tags (the recording time among them). AAC and ALAC are copied without loss;
    other codecs are converted to AAC."""
    exe = shutil.which("ffmpeg")
    if not exe:
        raise DriveError("ffmpeg is not installed (it is in environment.yml; update the conda environment)")
    part = dest.with_name(dest.stem + ".part" + dest.suffix)  # ffmpeg picks the format from the suffix
    part.unlink(missing_ok=True)
    encode = ["-c:a", "copy"] if codec.lower() in M4A_CODECS else ["-c:a", "aac", "-b:a", "128k"]
    try:
        try:
            done = subprocess.run(
                [exe, "-nostdin", "-v", "error", "-y", "-i", str(video), "-vn", "-sn", "-dn", "-map", "0:a:0",
                 "-map_metadata", "0", *encode, "-movflags", "+faststart", str(part)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=EXTRACT_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise DriveError(f"ffmpeg timed out after {EXTRACT_TIMEOUT}s") from None
        if done.returncode or not part.is_file() or not part.stat().st_size:
            lines = [line for line in done.stderr.strip().splitlines() if line.strip()]
            raise DriveError(f"ffmpeg could not take the sound out of the video: {lines[-1] if lines else 'no message'}")
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)


def skipped(data_dir: Path) -> dict[str, str]:
    """Drive ids that will never be imported (a video without sound, ...), with the reason."""
    try:
        found = json.loads((data_dir / SKIPPED_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in found.items()} if isinstance(found, dict) else {}


def remember_skipped(data_dir: Path, file_id: str, reason: str) -> None:
    found = skipped(data_dir)
    found[file_id] = reason
    data_dir.mkdir(parents=True, exist_ok=True)
    tmp = data_dir / (SKIPPED_FILE + ".tmp")
    tmp.write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, data_dir / SKIPPED_FILE)


def probe(path: Path) -> tuple[str, int]:
    """(recording start as UTC ISO text or "", duration in ms) from the file's own metadata."""
    exe = shutil.which("ffprobe")
    if not exe:
        return "", 0
    try:
        done = subprocess.run(
            [exe, "-v", "error", "-show_entries", "format=duration:format_tags=creation_time",
             "-of", "json", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        fmt = json.loads(done.stdout or "{}").get("format") or {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return "", 0
    tags = {key.lower(): value for key, value in (fmt.get("tags") or {}).items()}
    try:
        duration_ms = int(float(fmt.get("duration") or 0) * 1000)
    except ValueError:
        duration_ms = 0
    return tags.get("creation_time") or "", duration_ms


def encoder_of(path: Path) -> str:
    """The file's "encoder" tag ("com.apple.VoiceMemos (Watch Version ...)"), or ""."""
    exe = shutil.which("ffprobe")
    if not exe:
        return ""
    try:
        done = subprocess.run([exe, "-v", "error", "-show_entries", "format_tags=encoder",
                               "-of", "json", str(path)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        tags = (json.loads(done.stdout or "{}").get("format") or {}).get("tags") or {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return ""
    return str({key.lower(): value for key, value in tags.items()}.get("encoder") or "")


def device_of(path: str, audio: Path | None = None) -> str:
    """A subfolder's name wins. Otherwise Apple Voice Memos says in its encoder tag that
    it ran on a Watch; anything else gets GDRIVE_DEVICE (default "phone")."""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    if len(parts) > 1:
        label = parts[0]
    elif audio is not None and re.search(r"VoiceMemos \(Watch\b", encoder_of(audio)):
        label = "watch"
    else:
        label = os.environ.get("GDRIVE_DEVICE", "").strip() or "phone"
    return re.sub(r"\s+", " ", label).strip().lower()[:30]


def _utc(text: str) -> datetime | None:
    try:
        when = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


# A full date and time in a file name: "2026-04-05 16_23_09", "2026-04-05T16-23-09", "20260405_162309".
NAME_TIME = re.compile(r"(?<!\d)(20\d\d)-?(\d\d)-?(\d\d)[ _T-]+(\d\d)[-_:.]?(\d\d)[-_:.]?(\d\d)(?!\d)")


def time_in_name(name: str) -> datetime | None:
    """The recording time a recorder put in the file name, read as local time (TZ); None if there is none."""
    found = NAME_TIME.search(name)
    if not found:
        return None
    try:
        return datetime(*map(int, found.groups())).astimezone()
    except (ValueError, OverflowError, OSError):  # digits that are not a date
        return None


def recording_for(item: dict, audio: Path) -> dict:
    """A record shaped like one from Plaud's list, so the rest of the pipeline is shared.

    The recording time is the one stored inside the audio file; if there is none,
    the date and time in the file name; if there is none either, the file's modified time
    in Drive (often just the upload time).
    """
    created, duration_ms = probe(audio)
    when = _utc(created) or time_in_name(item["name"]) or _utc(item.get("modified") or "") or datetime.now(timezone.utc)
    return {
        "id": ID_PREFIX + item["id"],
        "name": Path(item["name"]).stem,
        "start_at": when.astimezone(timezone.utc).isoformat(timespec="seconds"),
        "duration": duration_ms,
    }


def known(manifest: dict) -> tuple[set[str], dict[str, dict]]:
    """Drive ids already handled, and imported entries by MD5."""
    ids: set[str] = set()
    by_md5: dict[str, dict] = {}
    for entry in list(manifest.values()):
        if entry.get("origin") != "gdrive":
            continue
        ids.add(entry.get("gdrive_id") or "")
        ids.update(entry.get("gdrive_same") or [])
        if entry.get("md5"):
            by_md5[entry["md5"]] = entry
    return ids, by_md5
