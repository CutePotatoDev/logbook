# Logbook

An offline ham radio logbook that runs as a small web app on your own computer, with a QRZ-like page you open
in any browser on your network, including phones. Your data stays in one SQLite file on your machine.
Nothing goes to the internet unless you switch it on.

FastAPI · SQLite · plain JavaScript. Python 3.11+ (tested on 3.13).

![The log: sortable columns, filters and search](docs/log.png)

## Start

    python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
    ./run.sh                      # port 8473, reachable from the LAN: http://<this-computer>:8473
    HOST=127.0.0.1 ./run.sh       # this computer only; PORT=... picks another port

Data lives in `data/` (database, backups, map tiles). To use another database file, set `LOGBOOK_DB=/path/logbook.db`.

## What it does

- **Quick entry:** log a QSO from one line: `ly2ab 40 cw 599 579 jonas @kaunas`. The full form covers contact,
  your station and QSL details. Callsigns show their country, flag and earlier QSOs as you type.
- **Logbooks:** a primary home log plus temporary ones for activations and events. You can merge them, and moved
  QSOs keep a note of where they came from.
- **Log:** sortable table with a choice of columns, filters by band, mode and date, a search bar (below) and
  bulk delete.
- **Overview and map:** totals, bands, modes and recent QSOs. A world map of QSOs uses OpenStreetMap tiles,
  saved on the server so map areas you have viewed keep working offline.
- **ADIF and CSV:** import ADIF (duplicates are skipped) and export ADIF or CSV, either a whole logbook or the
  filtered view.
- **QRZ:** download a file of QSOs not yet uploaded, ready for QRZ's ADIF import (private notes left out), then
  mark them as uploaded.
- **Online, each off until you switch it on in Settings → Online:**
  - DX spots from DXSummit, each marked as new country, new band or worked before.
  - Who heard you, from PSKReporter.
  - WSJT-X/JTDX logging over UDP.
- **Backups:** daily database copies, plus an optional hourly push of the log as plain ADIF text to your own
  GitHub repository.

## Screenshots

| Overview | New QSO, with earlier QSOs of the station |
|---|---|
| ![Overview: totals, bands, modes, QSOs per month](docs/overview.png) | ![New QSO form](docs/qso-form.png) |
| **Map** | **Phone** |
| ![World map of QSOs](docs/map.png) | <img src="docs/phone.png" alt="Log on a phone" width="260"> |

All screenshots show generated demo data (`scripts/seed_demo.py`).

## Searching the log

    ly lithuania            all words must match (call, name, QTH, country, grid, notes, comment, band, mode)
    ly OR yl                either word
    NOT ft8  /  -ft8        without it
    (ly OR yl) -cw          brackets group, "san marino" is one phrase
    band:20m mode:cw        one field: call name qth country grid notes comment band mode cont state iota date
    call:ly*  date:2025-05  * is a wildcard; date: matches from the start (all of May 2025)

## Online services

| Service | What is sent | How often |
|---|---|---|
| DX spots, [DXSummit](https://www.dxsummit.fi) | nothing (public list) | at most once a minute, only while the Spots tab is open |
| Who heard me, [PSKReporter](https://pskreporter.info) | your callsign only | at most every 5 minutes, only while the Heard tab or map layer is open |
| Map tiles, OpenStreetMap | map area requested | once per tile, then served from `data/maps/tiles.db` |
| Country list update, [country-files.com](https://www.country-files.com) | nothing | only when you click "Check for update" |

## WSJT-X / JTDX

1. Switch on **Log from WSJT-X** in Settings → Online (UDP port 2237 by default).
2. In WSJT-X or JTDX, open Settings → Reporting → UDP Server and enter this computer's LAN address (127.0.0.1 if
   it runs on the same computer) and the same port.

Each QSO saved in the "Log QSO" window goes into the logbook in use, and the same QSO is never logged twice.
Open pages show it within 10 seconds. If GridTracker or JTAlert already uses that port, pick another one.

## Backups

- **Server copies:** `data/backups/`, made daily, before every import and before a logbook is deleted. The newest
  30 are kept.
- **GitHub:** set up in Settings → Backups. The primary logbook and all settings are saved as `qsos-YYYY.adi`
  (one QSO per line), `logbook.json` and `settings.json`. They are committed hourly when something changed and
  pushed with an SSH deploy key the page creates (`data/git/deploy_key`, never shared). To restore, import the
  `.adi` files. Other git servers work too.

## Tests

    .venv/bin/python -m pytest    # API tests plus Chromium UI tests (needs /usr/bin/chromium)

## Credits

- Country data: Big CTY list by AD1C, [country-files.com](https://www.country-files.com).
- Flags: [flag-icons](https://github.com/lipis/flag-icons), MIT licence.
- Font: [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono), SIL Open Font License.
- Map: [Leaflet](https://leafletjs.com) (BSD licence) and [OpenStreetMap](https://www.openstreetmap.org/copyright)
  tiles, © OpenStreetMap contributors.
