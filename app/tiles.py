"""OpenStreetMap tiles shared by all devices, so map areas viewed once also work offline.

Browsers load tiles from OSM (normal website use) and PUT a copy to /osm/{z}/{x}/{y}.png;
GET serves the saved copy with its expiry time (X-Tile-Expires). The server never contacts OSM.
Following the OSM tile usage policy (https://operations.osmfoundation.org/policies/tiles/), tiles are
kept at least 7 days (at most 30), fetched again by a browser once expired, never downloaded in advance.
"""
import sqlite3
import time
from pathlib import Path

from . import db
OSM_MAX_ZOOM = 19
WEEK = 7 * 86400
PNG = b"\x89PNG\r\n\x1a\n"


_ready: set[Path] = set()


def path() -> Path:
    return db.db_path().parent / "maps" / "tiles.db"


def _db():
    p = path()
    if p not in _ready:                                     # once per file, not on every tile
        p.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(p, timeout=30)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("CREATE TABLE IF NOT EXISTS osm (z INT, x INT, y INT, data BLOB, expires REAL, PRIMARY KEY (z, x, y))")
        con.close()
        _ready.add(p)
    return sqlite3.connect(p, timeout=30)


def osm_get(z: int, x: int, y: int):
    """(png, expires) saved on the server, or None."""
    con = _db()
    try:
        return con.execute("SELECT data, expires FROM osm WHERE z=? AND x=? AND y=?", (z, x, y)).fetchone()
    finally:
        con.close()


def osm_put(z: int, x: int, y: int, data: bytes, expires: float):
    """Store a tile a browser has just loaded from OSM; kept 7-30 days."""
    if not (0 <= z <= OSM_MAX_ZOOM and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise ValueError("tile outside the map")
    if not data.startswith(PNG) or len(data) > 1_000_000:
        raise ValueError("not a map tile")
    now = time.time()
    expires = min(max(expires, now + WEEK), now + 30 * 86400)
    con = _db()
    try:
        con.execute("INSERT OR REPLACE INTO osm VALUES (?,?,?,?,?)", (z, x, y, data, expires))
        con.commit()
    finally:
        con.close()


def stats():
    """Number and total size of saved OSM tiles."""
    if not path().exists():
        return {"tiles": 0, "bytes": 0}
    con = _db()
    try:
        n, size = con.execute("SELECT count(*), coalesce(sum(length(data)), 0) FROM osm").fetchone()
        return {"tiles": n, "bytes": size}
    finally:
        con.close()
