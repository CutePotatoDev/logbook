"""SQLite storage. Column names follow ADIF field names (lowercase) to keep import/export lossless."""
import json
import os
import sqlite3
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "logbook.db"

# Station ("my_*") fields: stored as logbook defaults and snapshotted into each QSO.
STATION_FIELDS = [
    "station_callsign", "operator", "my_name", "my_gridsquare", "my_city", "my_country",
    "my_dxcc", "my_cq_zone", "my_itu_zone", "my_state", "my_cnty", "my_rig", "my_antenna", "tx_pwr",
]

QSO_FIELDS = [
    # contact
    "call", "qso_date", "time_on", "qso_date_off", "time_off", "band", "band_rx", "freq", "freq_rx",
    "mode", "submode", "rst_sent", "rst_rcvd", "name", "qth", "gridsquare", "country", "dxcc",
    "cont", "cq_zone", "itu_zone", "state", "cnty", "iota", "rx_pwr", "comment", "notes",
    # my station
    *STATION_FIELDS,
    # qsl
    "qsl_sent", "qsl_rcvd", "qslsdate", "qslrdate", "qsl_via",
    "lotw_qsl_sent", "lotw_qsl_rcvd", "eqsl_qsl_sent", "eqsl_qsl_rcvd",
    "qrz_status", "qrz_upload_date",
]

SCHEMA = f"""
CREATE TABLE IF NOT EXISTS logbooks (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    callsign TEXT NOT NULL,
    {", ".join(f"{f} TEXT" for f in STATION_FIELDS if f != "station_callsign")},
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE IF NOT EXISTS qsos (
    id INTEGER PRIMARY KEY,
    logbook_id INTEGER NOT NULL REFERENCES logbooks(id) ON DELETE CASCADE,
    {", ".join(f"{f} {'REAL' if f in ('freq', 'freq_rx') else 'TEXT'}" for f in QSO_FIELDS)},
    extra TEXT,               -- JSON: unknown ADIF fields, kept for lossless export
    dupe_key TEXT NOT NULL,   -- call|date|HHMM|band|mode
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX IF NOT EXISTS qsos_lb_date ON qsos(logbook_id, qso_date, time_on);
CREATE INDEX IF NOT EXISTS qsos_lb_call ON qsos(logbook_id, call);
CREATE INDEX IF NOT EXISTS qsos_dupe ON qsos(logbook_id, dupe_key);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);   -- JSON values
"""


def db_path() -> Path:
    return Path(os.environ.get("LOGBOOK_DB", DEFAULT_DB))


def connect() -> sqlite3.Connection:
    p = db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def init_db() -> None:
    with connect() as con:
        con.executescript(SCHEMA)
        cols = {r[1] for r in con.execute("PRAGMA table_info(logbooks)")}
        for c in ("start_date", "end_date"):                     # logbooks no longer have dates
            if c in cols:
                con.execute(f"ALTER TABLE logbooks DROP COLUMN {c}")


def dupe_key(q: dict) -> str:
    t = (q.get("time_on") or "").replace(":", "")[:4]
    return "|".join([
        (q.get("call") or "").upper(), q.get("qso_date") or "", t,
        (q.get("band") or "").lower(), (q.get("mode") or "").upper(),
    ])


def get_setting(key: str, default=None, con: sqlite3.Connection | None = None):
    if con is None:
        with connect() as con:
            return get_setting(key, default, con)
    row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_setting(key: str, value) -> None:
    with connect() as con:
        con.execute("INSERT INTO settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, json.dumps(value)))


# One primary logbook (the home log) and any number of temporary ones (activations, events), which are
# merged into it afterwards. The logbook in use is kept on the server, so every device shows the same one.
def logbook_roles(con: sqlite3.Connection) -> tuple[int | None, int | None]:
    """(primary id, id of the logbook in use)."""
    ids = [r[0] for r in con.execute("SELECT id FROM logbooks ORDER BY id")]
    pid = get_setting("primary_logbook", None, con)
    pid = pid if pid in ids else (ids[0] if ids else None)
    aid = get_setting("active_logbook", None, con)
    return pid, aid if aid in ids else pid


def all_settings() -> dict:
    with connect() as con:
        return {k: json.loads(v) for k, v in con.execute("SELECT key, value FROM settings ORDER BY key")}
