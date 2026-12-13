# Tumblr Content Manager (TCM) V3

TCM is a desktop app for archiving Tumblr posts and media, browsing local archives, composing NPF posts, and queueing photo uploads. Tumblr publishing and Gemini captions require credentials configured in **Settings**.

## Requirements

- Python 3.12 or newer
- Linux, macOS, or Windows with a working Qt desktop environment

## Run from source

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py
```

On Linux, `./run_tcm.sh` activates the project virtual environment and launches the app. It accepts the same command-line options as `main.py`.

## Command-line options

```text
python main.py --debug   # show DEBUG-level logs in the terminal
python main.py --dev     # enable Developer tools and DEBUG-level logs
```

`--dev` implies `--debug`. Developer mode keeps the selected Tumblr blog but redirects all archive output to an isolated local sandbox under the TCM user data folder. Use the **Developer** tab to inspect diagnostics or open the sandbox. Live actions through Automator and Publisher, including external AI caption requests, are blocked while `--dev` is active. Omit `--dev` for normal publishing and uploads. `--debug` alone does not change app behavior.

## User data and credentials

- App settings are stored in `config.json` beside the running app: beside `main.py` for source runs, or beside the executable for packaged builds. The file is created on first launch. This keeps settings with portable copies of TCM.
- Existing settings from earlier V3 builds are read from the operating system's per-user config folder and migrated beside the app on first launch. Logs remain under the operating system's per-user log folder; caches remain under its per-user data folder.
- API credentials are stored as plain text in the app's `config.json`, with restrictive file permissions where the operating system supports them. Keep the app folder private and do not include this file in diagnostic reports or share it.
- Archive output and its SQLite database are stored in the selected profile folder.

## Development

Install the optional test dependency with `python -m pip install -e '.[dev]'`. Run the suite with `python -m pytest`.

The application is organized into `core/` (startup, settings, paths, logging, and shared events) and feature modules under `modules/`. Feature modules expose manifests and load their UI lazily. Archiver sub-tabs live under `modules/archiver/submodules/`.
