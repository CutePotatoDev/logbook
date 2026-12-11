# Logbook (LY7LS)

Offline ham radio logbook. FastAPI + SQLite + vanilla JS. Data: `data/logbook.db`.

    ./run.sh                     # http://127.0.0.1:8473
    HOST=0.0.0.0 ./run.sh        # allow LAN access
    .venv/bin/python -m pytest   # API + Chromium E2E tests (screenshots in tests/artifacts/)

Setup on a new machine: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`

## Searching the log

    ly lithuania          all words must match (call, name, QTH, country, grid, notes, comment, band, mode)
    ly OR yl              either word
    NOT ft8   or   -ft8   without it
    (ly OR yl) -cw        brackets group; "san marino" searches two words together
    band:20m mode:cw      one field: call name qth country grid notes comment band mode cont state iota date
    call:ly*  date:2025-05   * is a wildcard; date: matches from the start (May 2025)

## Data sources (bundled, work offline)

- `app/data/cty.csv`: callsign prefix → country list, Big CTY by AD1C (https://www.country-files.com). Settings → Import → Countries → "Check for update" downloads the newest list into `data/cty.csv`, which is then used instead; the bundled file stays as the fallback.
- `static/flags/`: country flags from flag-icons (https://github.com/lipis/flag-icons, MIT licence); `dxcc.json` maps DXCC entity names to flags, built with `scripts/make_flags.py`.
- `static/fonts/`: JetBrains Mono 2.304 regular and bold, used for callsigns and the logbook name (https://github.com/JetBrains/JetBrainsMono, SIL Open Font License, `OFL.txt`), cut down with `pyftsubset` (fonttools) to Latin, Greek, Cyrillic and symbols as WOFF2, ligatures left out.
- Map: Leaflet (`static/vendor/leaflet`, BSD licence) with OpenStreetMap tiles; tiles your browsers load are saved in `data/maps/tiles.db` and shared by all devices (`app/tiles.py`).

## DX spots (online)
Off until switched on in Settings → Online; while off, nothing is asked from DXSummit.

The Spots tab shows the newest DX cluster spots from DXSummit (https://www.dxsummit.fi, public JSON API, no login,
no callsign sent), fetched at most once a minute and only while the tab is open. Each spot is marked against the log:
new country, new band, or worked before. Click or tap a spot to log it with call, frequency and mode filled in.

## Who heard me (online)
Off until switched on in Settings → Online; while off, nothing is asked from PSKReporter.

The Heard tab and the map's "Heard" layer list the stations that heard the logbook callsign in the last 1, 6 or
24 hours, from PSKReporter (https://pskreporter.info). Only the callsign is sent, at most once every 5 minutes
(PSKReporter's limit), and only while the tab or layer is open. Distances are from the logbook's grid square.

## WSJT-X logging (local network)
Off until switched on in Settings → Online (UDP port, default 2237). In WSJT-X or JTDX: Settings → Reporting →
UDP Server = this computer's LAN address (127.0.0.1 if it runs here), same port. Each QSO saved in the
"Log QSO" window is added to the logbook in use; the same QSO twice is not logged again. Open pages refresh
within 10 seconds. Nothing is sent back to WSJT-X.

## Backups

- Copies of the database: `data/backups/`, every day, before each import and before a logbook is deleted (newest 30 kept).
- GitHub (Settings → Backups, optional, set up entirely on the page): the primary logbook (not temporary ones) and all settings as flat
  text in `logbook/` of the repository: `qsos-YYYY.adi` (one QSO per line), `logbook.json`, `settings.json`.
  Committed every hour when something changed and before imports and deletes, in the internal working repository
  `data/git-backup` (managed by the logbook), then pushed. Access: an SSH deploy key the page creates (`data/git/deploy_key`, never committed), added
  to the GitHub repository with write access. GitHub's server keys ship in `app/data/github_known_hosts`
  (from api.github.com/meta, fingerprints checked against GitHub's docs). Other git servers: enter their address.
  Restore: import the `.adi` files (Settings → Import). Code: `app/gitbackup.py`.
