# Recorder

[![tests](https://github.com/gadelkareem/recorder/actions/workflows/tests.yml/badge.svg)](https://github.com/gadelkareem/recorder/actions/workflows/tests.yml)

A private, searchable library of your voice recordings: everything you record with a
[Plaud](https://plaud.ai) device, plus any audio you drop in a Google Drive folder (phone or
watch voice memos, for example). It downloads every recording from your Plaud account and
the Drive folder, gives each one a transcript, title, summary, tags and speaker labels, and
serves them in a local web page and an MCP server.

Everything except the download runs on your own machine with local models: no recording,
transcript or summary is sent to any AI service.

![The library: every recording in a sortable table, with search, filters and tags](docs/library.png)

![A recording: audio player, summary, speakers, and the transcript with timestamps](docs/transcript.png)

![A Watch voice memo imported from Google Drive and transcribed locally](docs/watch-memo.png)

<details>
<summary>Dark mode</summary>

![The same recording in dark mode](docs/transcript-dark.png)

</details>

The recordings in the screenshots are invented examples.

## What you get

- **Every recording, kept locally.** Audio and transcript are saved side by side under
  `library/`, named by date and time.
- **Transcripts for all of them.** Plaud's own transcript is used when a recording has
  one; the rest are transcribed on your machine with Whisper. Mixed-language recordings
  work: the language is detected for every 30 seconds.
- **Titles, summaries and tags** written by a local LLM for recordings Plaud has not
  summarised.
- **Speaker labels** (`Speaker 1`, `Speaker 2`) on local transcripts (Docker route), like the ones Plaud
  gives its own.
- **A viewer page.** Sort, search across all transcript text, filter by tag or by
  speaker, play from any timestamp, copy a transcript as text. Recordings still being
  downloaded, transcribed or summarised are listed with their status, and the page
  refreshes itself. Light and dark mode.
- **Recordings from other devices too (optional).** Audio and video files dropped in a
  Google Drive folder (a phone's or an Apple Watch's voice memos, screen or camera
  recordings, for example) are downloaded read-only and handled like Plaud recordings: local
  transcript, speakers, title, summary, tags. Of a video only the sound is kept. They keep
  the time they were recorded, and Apple Watch memos are labelled `watch`. See
  [Google Drive folder](#google-drive-folder-optional).
- **Transcripts where your assistant can read them (optional).** A text-only copy of every
  transcript, with an index and clock times on every line, kept up to date in a Google Drive
  folder for assistants that cannot reach the library. See
  [Transcripts in Google Drive](#transcripts-in-google-drive-optional).
- **Name the speakers.** Rename "Speaker 1" to a person's name in the viewer; the
  transcript files change with it. See [Renaming speakers](#renaming-speakers).
- **An MCP server**, so an AI assistant can search the library: on the same machine, or
  from another computer on the home network with a token.
- **Hands-off.** Run it hourly; finished recordings are skipped, so each run only handles
  what is new.

## Quick start

| | Docker (Windows, Linux, any CPU) | macOS (Apple Silicon) |
| --- | --- | --- |
| Needs | Docker | conda (Miniconda or Miniforge), Node.js for the login |
| Engines | `faster-whisper`, `llama.cpp`, `sherpa-onnx` | MLX Whisper, MLX LLM |
| Start | `login.ps1`, then `docker compose up -d --build` | `./run.sh` |
| Hourly runs | built in | `./schedule.sh install` |
| Viewer | <http://127.0.0.1:8765> | `library/index.html` opens by itself |

Details for each are in [Docker](#docker-always-on-pc) and [macOS](#macos) below. The
first run downloads the models once (about 7 GB with Docker); after that it works offline
apart from the calls to Plaud.

## macOS

```
./run.sh
```

That one command:

1. Creates the `recorder` conda environment from `environment.yml` (first run only).
2. Logs in to Plaud if there is no saved login: your browser opens, you approve once.
3. Downloads the audio of every recording into `library/audio/`.
4. Saves a transcript for each into `library/transcripts/`. Plaud's own transcript is
   used when the recording has one (it has speaker labels); the rest are transcribed
   on this machine with Whisper (MLX, Apple Silicon).
5. Writes a title and short summary for recordings Plaud has not summarised, with a
   local LLM (MLX).
6. Tags every recording (3 to 5 tags from its title and summary, same local LLM).
   Recordings too short to summarise get a title that says so (`No summary · first words`
   or `No speech`).
7. Builds and opens `library/index.html`, the viewer page shown above.

Run it again any time: finished recordings are skipped, so it only handles new ones.
Ctrl-C is safe.

### Automatic runs

```
./schedule.sh install        # every 60 minutes while the Mac is awake, and at login
./schedule.sh install 30     # another interval, in minutes
./schedule.sh status
./schedule.sh uninstall
```

This installs a per-user launchd job that runs `./run.sh` in the background and logs to
`library/auto.log`. It never opens the browser: if the Plaud login expires you get a
notification to run `./run.sh` once by hand. Only one run happens at a time, so a manual
`./run.sh` during a scheduled run just exits.

## Docker (always-on PC)

Three containers: `recorder-sync` checks Plaud (and the Google Drive folder, if set) every
hour and does all the work on the CPU with the portable engines (`faster-whisper`,
`llama.cpp`, `sherpa-onnx`); `recorder-viewer` serves the library page; `recorder-mcp`
serves the MCP tools on the home network (off without `MCP_TOKEN`). Only Docker Desktop is needed; nothing else is installed on the PC.

```
powershell -ExecutionPolicy Bypass -File .\login.ps1   # once: Plaud login, opens a link
docker compose up -d --build                           # start (and after code changes)
docker logs -f recorder-sync                           # watch a run
```

- Viewer: <http://127.0.0.1:8765>. It has no login, so never forward it to the internet.
- `login.ps1` runs Plaud's login CLI in a throwaway Node container and saves the token in
  `%USERPROFILE%\.plaud`, which `recorder-sync` mounts. When the log says `LOGIN EXPIRED`,
  run it again.
- Models are downloaded once into the `recorder_models` volume (about 7 GB) and survive rebuilds.
- The containers restart with Docker (`restart: unless-stopped`). Docker Desktop must be set
  to start at sign-in, and the PC must sign in by itself after a reboot.
- Each run is also logged to `library\auto.log`.

Settings go in a `.env` file next to `docker-compose.yml`:

| Variable | Purpose |
| --- | --- |
| `SYNC_INTERVAL` | Seconds between runs (default 3600). A long run also checks for new recordings this often, and lists them with their audio. |
| `SYNC_ARGS` | Extra `sync.py` options, for example `--limit 3` for a first test. |
| `VIEWER_BIND` | `127.0.0.1` (default, this PC only) or `0.0.0.0` (home network). |
| `VIEWER_PORT` | Viewer port (default 8765). |
| `TZ` | Time zone for recording times (default `Europe/Berlin`). |
| `HF_HUB_OFFLINE=1` | Set once the models are downloaded: no more calls to Hugging Face. |
| `PLAUD_TOKEN_DIR` | Folder with `tokens.json` (default `%USERPROFILE%\.plaud`). |
| `WHISPER_MODEL`, `WHISPER_THREADS`, `WHISPER_DETECT_EVERY`, `DIARIZE` | As in the table below. |
| `GDRIVE_FOLDER_ID`, `GDRIVE_REMOTE`, `GDRIVE_DEVICE`, `RCLONE_CONFIG_DIR` | Optional Google Drive source, see [Google Drive folder](#google-drive-folder-optional). |
| `TRANSCRIPTS_REMOTE`, `TRANSCRIPTS_PATH` | Optional text copy of every transcript in Google Drive, see [Transcripts in Google Drive](#transcripts-in-google-drive-optional). |
| `ALERT_WEBHOOK_URL`, `ALERT_AFTER_MINUTES` | Optional alert: when runs have failed for this long (default 30 minutes), POST `{"title", "message"}` as JSON to this address, for example a Home Assistant webhook that notifies your phone. Repeated daily, plus one message when it works again. It names only the kind of problem, never a recording. Treat the address as a secret. |

MCP server for an AI assistant on the same PC (the container must be running). Give your
MCP client this command:

```
docker exec -i recorder-sync python mcp_server.py
```

MCP from another computer on the home network: the `mcp` service in `docker-compose.yml`
serves the same read-only tools over HTTP at `http://<this PC>:8770/mcp`. Every request
needs `Authorization: Bearer <MCP_TOKEN>`; the
token is `MCP_TOKEN` in `.env` (at least 24 characters; without it the service does not
start). `MCP_BIND=0.0.0.0` opens it to the home network (default: this PC only); `MCP_PORT`
and `MCP_ALLOWED_HOSTS` change the port and the accepted host names. Only `localhost` and
`127.0.0.1` are accepted by default, so add this PC's name or address for other computers, for
example `MCP_ALLOWED_HOSTS=my-pc.local:*,localhost:*,127.0.0.1:*`. Plain HTTP, no login
besides the token: never forward the port on the router.

- An AI client with HTTP support: add that address as a streamable HTTP server, with the
  header `Authorization: Bearer <MCP_TOKEN>`.
- An AI client that only starts stdio servers: bridge with
  `npx mcp-remote http://<this PC>:8770/mcp --allow-http --header "Authorization: Bearer ${MCP_TOKEN}"` (needs Node.js).

## Windows without Docker

The same pipeline runs natively on Windows with the portable engines. `sync.py` picks them
automatically when it is not on Apple Silicon. Use this or Docker, not both.

Needed once: Miniconda or Miniforge, and Node.js (only for the browser login).

```
powershell -ExecutionPolicy Bypass -File .\run.ps1 --limit 3     # first test
powershell -ExecutionPolicy Bypass -File .\schedule.ps1 install  # then every 60 minutes
```

`run.ps1` creates the conda environment from `environment.portable.yml`. The scheduled
task runs while you are logged on and logs to `library\auto.log`. These two scripts have
not been run on Windows yet.

On a CPU-only PC, transcription is slow. Settings to lighten it:

| Environment variable | Purpose |
| --- | --- |
| `WHISPER_MODEL` | `large-v3-turbo` (default), or `small` / `base` for speed at lower accuracy. |
| `WHISPER_DEVICE`, `WHISPER_COMPUTE` | `auto` by default; `cuda` and `float16` for an NVIDIA GPU. |
| `WHISPER_THREADS` | CPU threads for Whisper (default: library's choice). |
| `WHISPER_DETECT_EVERY` | Check the language on every Nth 30 s section (default 4; 1 is most exact, slower). |
| `WHISPER_VAD=1` | Skip silence: much faster on long quiet recordings, but quiet speech can be lost. |
| `SUMMARY_MODEL` | `<hf repo>:<file>.gguf` or a path to a `.gguf` file. Default is a 7B model (about 5 GB of RAM); pick a 3B one for small machines. |
| `DIARIZE=0` | Turn speaker labels for local transcripts off. |
| `DIARIZE_THRESHOLD` | How different two voices must be to count as two speakers. Higher gives fewer speakers. Default: 0.55 up to 15 minutes, rising to 0.7 for an hour or more. |
| `DIARIZE_MIN_SHARE` | Speakers with less than this share of the talk time are folded into their neighbour (default 0.02). |
| `DIARIZE_THREADS` | CPU threads for speaker labels (default 4). |

Or let the PC only collect: `.\run.ps1 --no-local --no-summary` downloads audio and
Plaud's own transcripts and needs no models.

## Login

The login is Plaud's official OAuth flow, done by Plaud's CLI (`@plaud-ai/cli`, run
through `npx`, never installed globally). It stores a token in `~/.plaud/tokens.json`.
`sync.py` refreshes that token itself when it expires, so there is no header to copy
from the browser. If Plaud ever rejects the saved login, `run.sh` opens the login again
and carries on.

## Options

```
./run.sh --limit 5         # only the 5 newest (good first test)
./run.sh --since 2026-01-01
./run.sh --no-local        # no local Whisper: audio + Plaud's transcripts only
./run.sh --force-local     # transcribe everything locally, ignore Plaud's transcripts
./run.sh --refresh         # re-check Plaud for recordings that were transcribed locally
./run.sh --language ar     # force one Whisper language (default: detected per section)
./run.sh --no-summary      # skip local titles, summaries and tags
./run.sh --model mlx-community/whisper-large-v3-mlx
```

| Environment variable | Purpose |
| --- | --- |
| `RECORDER_LIBRARY` | Where to put the library (default `./library`; the old name `PLAUD_LIBRARY` still works). |
| `PLAUD_REGION` | Sent as `x-pld-region` if your account needs it. |
| `WHISPER_MODEL`, `WHISPER_LANGUAGE` | Defaults for `--model` / `--language`. |
| `SUMMARY_MODEL` | Default for `--summary-model` (`mlx-community/Qwen2.5-14B-Instruct-4bit`). |
| `NO_OPEN=1` | Do not open the viewer when the run ends. |
| `NO_LOGIN=1` | Never open the browser login (unattended runs); fail with a message instead. |

## Google Drive folder (optional)

Recordings made with something else (a phone's or a watch's voice recorder, for example)
can join the same library: put the audio or video files in a Google Drive folder and every
run downloads the new ones. They are then handled like a Plaud recording without a Plaud
transcript: local Whisper, speaker labels, title, summary and tags. Nothing in Drive is
changed or deleted.

The feature is off until `GDRIVE_FOLDER_ID` is set. Downloads are done by
[rclone](https://rclone.org/drive/), which is in the conda environments and the Docker image.

1. Log in to Google once, read-only. On a computer with a browser:

   ```
   rclone config create gdrive drive scope=drive.readonly
   ```

   Your browser opens; approve, and rclone saves the login in its config file
   (`rclone config file` shows where). For Docker, copy that file to
   `rclone/rclone.conf` next to `docker-compose.yml` (the folder is git-ignored; another
   folder: `RCLONE_CONFIG_DIR`). It holds your Drive login: keep it private.

   No rclone on the PC? The image has it, and the container can run the login if its
   login page is reachable from your browser. (`rclone config create ... config_is_local=false`
   does not work here: it asks for a token made by `rclone authorize` on another machine.)
   Save the two lines below as `fwd.py` (rclone's login page listens only on the container's
   loopback; this forwards it), then run the command and open the link it prints in the
   browser on the same PC:

   ```
   import socket, threading
   def pipe(a, b):
       try:
           while (d := a.recv(65536)): b.sendall(d)
       except OSError: pass
       finally:
           for s in (a, b):
               try: s.shutdown(socket.SHUT_RDWR)
               except OSError: pass
   srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
   srv.bind(("0.0.0.0", 53683)); srv.listen(5)
   while True:
       c, _ = srv.accept(); u = socket.create_connection(("127.0.0.1", 53682))
       threading.Thread(target=pipe, args=(c, u), daemon=True).start()
       threading.Thread(target=pipe, args=(u, c), daemon=True).start()
   ```

   ```
   docker compose run --rm --no-deps -T -p 127.0.0.1:53682:53683 -v "${PWD}:/fw:ro" sync bash -c "python /fw/fwd.py & exec rclone config create gdrive drive scope=drive.readonly"
   ```

   The container's log prints `http://127.0.0.1:53682/auth?state=...`; approve in the
   browser and the command ends by itself, with the login in `rclone/rclone.conf`.
   (Windows PowerShell; run it from a folder that holds only `fwd.py`, not the project folder.)
2. Set the folder: `GDRIVE_FOLDER_ID=<id>` in `.env` (Docker) or the environment. The id is
   the last part of the folder's URL, `https://drive.google.com/drive/folders/<id>`.
3. Run as usual (`docker compose up -d --build`, `./run.sh`, ...).

| Environment variable | Purpose |
| --- | --- |
| `GDRIVE_FOLDER_ID` | The Drive folder to import from. Empty: the feature is off. |
| `GDRIVE_REMOTE` | Name of the rclone remote (default `gdrive`). |
| `GDRIVE_DEVICE` | Label for files in the folder itself (default `phone`). Files in a subfolder are labelled with the subfolder's name, for example `watch`. Apple Voice Memos files recorded on an Apple Watch are labelled `watch` from the file's encoder tag. |
| `RCLONE_CONFIG` | rclone's own setting: where its config file is (in Docker: `/rclone/rclone.conf`). |

- A file is imported once: it is recognised by its Drive file id, and by its MD5 if the
  same audio is uploaded again. Files with the same name are separate recordings.
- The recording time is the one stored inside the audio file; if there is none, the date and
  time in the file name (`2026-04-05 16_23_09`, read as local time); if there is none either,
  the file's modified time in Drive.
- The viewer and the MCP server show these recordings as "From Google Drive" with the
  device label; searching for the label finds them.
- Videos (`.mov`, `.mkv`, `.webm`, `.avi`, ... and `.mp4` files that hold pictures) are
  transcribed too. Only the sound is kept, as an `.m4a` file: ffmpeg copies the audio track
  (AAC, ALAC) or converts it to AAC, then the downloaded video is deleted. The video needs
  as much free disk space as its size while it is handled. The viewer marks these "video".
- A video without sound, or one ffmpeg cannot read, is skipped and not downloaded again; it
  is listed with the reason in `library/data/gdrive_skipped.json`. Remove its line there to
  try it again.
- Deleting a file in Drive does not remove it from the library.

## Transcripts in Google Drive (optional)

The library lives on one computer. To let an AI assistant that cannot reach that computer
(a cloud session, a phone app) read the transcripts, every run can keep a text copy of them
in a Google Drive folder. Text only: no audio is uploaded.

The folder is written for a reader who sees nothing else:

- `README.md` explains the layout and how to read a file.
- `INDEX.md` lists the months with counts and says when the copy was last updated.
- `LATEST.md` lists the newest 60 recordings.
- `YYYY-MM/_INDEX.md` lists every recording of that month: date, weekday, start time,
  length, title, source, speakers, tags, file name.
- `YYYY-MM/<name>.md` is one recording: date and weekday, start and end time with the time
  zone, length, source and device, language, speakers, tags, the summary, and the transcript
  with the clock time and the time since the start on every line, for example
  `[10:54:12 | +00:00:12] **Speaker 1:** ...`.

Set it up:

1. Make a second rclone remote that may write, with the `drive.file` scope. With that scope
   rclone can only see and change the files it uploaded itself, nothing else in your Drive:

   ```
   rclone config create gdrive-export drive scope=drive.file
   ```

   In Docker, make it the same way as the read-only remote in
   [Google Drive folder](#google-drive-folder-optional), with this name and scope. Both
   remotes live in the same rclone config file.
2. Set `TRANSCRIPTS_REMOTE=gdrive-export` in `.env` (Docker) or the environment.
3. Run a sync. rclone makes the folder (default name `Recorder transcripts`, in the top
   level of the Drive) and the log prints its Drive folder id.

| Variable | Meaning |
| --- | --- |
| `TRANSCRIPTS_REMOTE` | Name of the rclone remote to upload with. Empty: the feature is off. |
| `TRANSCRIPTS_PATH` | Folder in that Drive (default `Recorder transcripts`). |

- The folder is a mirror of the library: every run rewrites it, uploads only the files
  that changed, and removes files that are no longer in the library (to Drive's bin).
  Anything changed or added there by hand is replaced or removed, so give it a folder of
  its own. Do not point it at a folder that holds other files.
- The same text is kept in `library/export/`.
- Tell your assistant where to look, for example: "Transcripts of my recordings are in the
  Google Drive folder with id `<id>`. Read `README.md` there first, then `LATEST.md` or the
  month's `_INDEX.md`, then open the recording's file."
- Your transcripts are then stored with Google. Leave the feature off if that is not
  acceptable for what you record.

## Renaming speakers

In the viewer, the ✎ button next to a speaker ("Speaker 1") asks for a name. Every line of that
speaker in that recording changes, in the viewer and in the files (`library/data/t/<id>.js`
and `library/transcripts/*.md`, so search and the MCP server see the name too). A name that
already exists in the recording merges the two speakers. Names are per recording: "Speaker 1"
in another recording is someone else. A small service in the sync container does the writing
(nginx forwards `/api/rename`; its port is not published). It has no login, like the viewer:
anyone who can open the viewer can rename. It does not work from a `library/index.html` opened
as a file. Re-running speaker detection (a new `DIARIZE_VERSION`) or re-transcribing a
recording starts over with "Speaker 1", ...

## Files

Audio and transcript share a name, so they can be matched without the viewer:

```
library/audio/2026-11-09_1213_<name>_<id>.ogg
library/transcripts/2026-11-09_1213_<name>_<id>.md
```

The date and time are the local recording start. `library/data/manifest.json` maps
every Plaud id to its files (recordings from Google Drive have the id `gdrive-<file id>`).

## Languages

Whisper normally decides the language from the first 30 seconds, which goes wrong when
a recording opens with noise or switches language. Here the language is detected for
every 30-second section, and each stretch is transcribed in its own language, so a
recording with Arabic and English parts gets both. The languages found are shown next
to the transcript (for example `ar+en`).

## Speaker labels

Plaud's transcripts come with speaker labels. Local transcripts get the same kind
(`Speaker 1`, `Speaker 2`, numbered in order of first appearance) from `sherpa-onnx`
speaker diarization, which runs on the CPU with two small models (about 30 MB, downloaded
once from the sherpa-onnx GitHub releases, no account). It is part of the portable
environment only (`environment.portable.yml`).

Local transcripts made before this existed are labelled once on the next run, without
transcribing again (`diarize_v` in the manifest records it). On a CPU it takes roughly a
tenth of the recording's length.

The labels are rough. Checked against Plaud's own labels on short recordings: clean
two-person conversations mostly match, but similar voices are sometimes merged into one
speaker and noisy recordings can be split into too many. Long recordings use a stricter
threshold, and speakers with under 2% of the talk time are folded into their neighbour.
Tune with `DIARIZE_THRESHOLD`, or turn it off with `DIARIZE=0`.

## MCP server

`mcp_server.py` lets an AI assistant (any MCP client) explore the library: it is read-only,
works on the local files, and never contacts Plaud.

| Tool | What it does |
| --- | --- |
| `library_overview` | Counts, hours, date range, recordings per month. |
| `list_recordings` | Recordings by date range, title, tag, minimum length. |
| `search_transcripts` | Text search over titles, summaries and transcripts, with timestamps. |
| `get_recording` | One recording's details, summary and file paths. |
| `get_transcript` | The transcript, paged. |

It speaks MCP over stdio. On the Mac the command to start it is `mcp.sh`; most MCP clients
take a config entry like this, with the full path:

```json
{ "mcpServers": { "recorder": { "command": "/full/path/to/recorder/mcp.sh" } } }
```

## Tests

The tests use made-up data and need no models, Plaud login or network. GitHub runs them on
every push to `main` and on pull requests.

```sh
conda env create -f environment.test.yml
conda run -n recorder_test python -m pytest tests
```

## Limits

- Plaud's public API is read-only: transcripts made here cannot be uploaded back into
  the Plaud app. The local viewer is the replacement.
- Speaker labels on local transcripts are rough, and have no names (see Speaker labels).
- The first local transcription downloads the Whisper model (about 1.6 GB); the first
  summary downloads the LLM (about 8 GB on Apple Silicon, about 4.5 GB elsewhere).
- Each machine keeps its own `library/` and its own Plaud login. To move a library, copy
  the whole folder; paths inside it are relative.
- Local titles and summaries are rough: a reference to find things, not a record.
- On noise Whisper can still invent a few words; repeated filler is filtered out.
- `library/` holds private recordings and is git-ignored.
