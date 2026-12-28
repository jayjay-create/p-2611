<!-- devloop: 0.242.0 508737215 -->
# Environment

How this project runs on a developer's machine.

## What it needs

- macOS to run; the tests other than the helper's also run without it.
- Python 3.14, and nothing outside the standard library at runtime.
- `swiftc` (Command Line Tools), to build `helper/reminders.swift`.
- uv for the development tools (`uv sync`), Node with npm for Biome (`npm ci`).
- Chromium for the page tests (`uv run playwright install chromium`).
- gitleaks and osv-scanner on the PATH for the checks. `make check` runs every blocking
  one.

## Processes and ports

One process, `haushalt.daemon`: it serves the page on `127.0.0.1:8747` and runs the
household every five minutes and after each write. A launchd user agent,
`local.haushalt`, starts it at login and keeps it running. Nothing else has to run.

## Running it

On the real data, with real Apple Reminders:

    ./install.command     # build the helper, ask for access, start at login
    ./stop.command        # stop it; the data stays

The page needs the install's secret, which the double-click link carries after `#`
(`~/Desktop/Haushalt.webloc`). Without it the page only says how to open it.

To try it without touching anything of the person's (stand-in instead of Reminders,
every path in a temporary directory):

    t=$(mktemp -d) && mkdir "$t/icloud"
    python3.14 -m haushalt.daemon --port 8793 --data "$t/data" --icloud "$t/icloud" \
        --fake-bridge "$t/reminders.json"
    open "http://127.0.0.1:8793/#$(cat "$t/data/token")"   # in a second terminal

Without `--fake-bridge` the daemon works on real Reminders. To try the install script
alone: `./install.command --home "$t" --no-load --no-access`.

## Tests and tools

    uv run pytest                        # household, bridge, HTTP and page
    uv run pytest tests/test_page.py     # the page in Chromium
    uv run ruff format . && uv run ruff check . && uv run mypy
    node_modules/.bin/biome check

The helper's test works on real Reminders, on the Mac only and only when asked for. It
makes two lists, "Haushalt-Test 1" and "Haushalt-Test 2", which are deleted by hand
afterwards:

    HAUSHALT_MAC_HELPER_TEST=1 uv run pytest tests/test_helper_mac.py

No run costs money.

## After a change

- Python: restart the daemon, `./install.command` or
  `launchctl kickstart -k gui/$UID/local.haushalt`. The page's files are read anew on
  each request: reload the browser.
- `helper/reminders.swift` or `helper/Info.plist`: run `./install.command`, which builds
  and signs the helper again. macOS may then ask for access to Reminders again.
- The folder of the project moved, or another Python: run `./install.command` again.
- After a pull: `uv sync` and `npm ci`.

## Stored data

Beside `data.json` the data directory holds `token` (the secret, mode 0600), `install-id`
(names this install's copy, `iCloud Drive/haushalt/data-<id>.json`) and `copied` (what was
last written there; a copy that differs from it is not written over).

`~/Library/Application Support/haushalt/data.json`, with `"schema": 1`. A file of another
schema, or one that cannot be read, is reported and left as it is. A change of the stored
form needs a new schema number and a step that carries the old form over.

## Installed outside the project

- `uv run playwright install chromium`, into `~/Library/Caches/ms-playwright`

## Language

language: German
language-recorded: 2026-12-28
