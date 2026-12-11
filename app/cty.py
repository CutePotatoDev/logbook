"""Callsign -> DXCC entity lookup using the Big CTY list (app/data/cty.csv, country-files.com).

cty.csv row: primary prefix, name, DXCC number, continent, CQ, ITU, lat, lon (west positive),
UTC offset, then space-separated prefixes. A prefix may carry overrides: (cq) [itu] <lat/lon>
{continent} ~utc~. Entries starting with '=' are exact callsigns.
The bundled list can be updated from the page (Settings → Import → Countries): the new list is saved
next to the database and used from then on; the bundled one stays as the fallback.
"""
import csv
import email.utils
import io
import os
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from . import db

BUNDLED = Path(__file__).resolve().parent / "data" / "cty.csv"
BUNDLED_DATE = "2026-11-30"          # release date of the bundled list: change it when replacing the file
URL = "https://www.country-files.com/bigcty/cty.csv"
UA = {"User-Agent": "offline-logbook/1.0 (country list)"}
_lock = threading.Lock()


def path() -> Path:
    """The list in use: an updated one in the data folder, else the bundled one."""
    p = db.db_path().parent / "cty.csv"
    return p if p.exists() else BUNDLED
OVERRIDE = re.compile(r"\((\d+)\)|\[(\d+)\]|<([-\d.]+)/([-\d.]+)>|\{(\w+)\}|~([-\d.]+)~")
# suffixes after "/" that do not change the entity
NOISE = {"P", "M", "MM", "AM", "QRP", "A", "R", "B", "LH", "J", "T"}


def _tables() -> tuple[dict, dict, int]:
    return _load(str(path()))


@lru_cache(maxsize=2)
def _load(file: str) -> tuple[dict, dict, int]:
    return _parse(Path(file).read_bytes().decode("ascii"))


def _parse(text: str) -> tuple[dict, dict, int]:
    prefixes, exact = {}, {}
    for row in csv.reader(io.StringIO(text)):
        primary, name, dxcc, cont, cq, itu, lat, lon = row[:8]
        if primary.startswith("*"):          # WAE-only entity: its prefixes fall back to the DXCC parent
            continue
        base = {"country": name, "dxcc": dxcc, "cont": cont, "cq_zone": cq, "itu_zone": itu,
                "lat": float(lat), "lon": -float(lon)}     # store east-positive longitude
        for token in row[9].rstrip(";").split():
            info = dict(base)
            for m in OVERRIDE.finditer(token):
                if m.group(1): info["cq_zone"] = m.group(1)
                if m.group(2): info["itu_zone"] = m.group(2)
                if m.group(3): info["lat"], info["lon"] = float(m.group(3)), -float(m.group(4))
                if m.group(5): info["cont"] = m.group(5)
            key = OVERRIDE.sub("", token)
            if key.startswith("="):
                exact[key[1:]] = info
            else:
                prefixes[key] = info
    return prefixes, exact, max(len(k) for k in prefixes)


def _prefix_part(call: str) -> str:
    """The part of a callsign that decides the entity: DL/LY7LS -> DL, LY7LS/P -> LY7LS."""
    parts = [p for p in call.split("/") if p and p not in NOISE and not p.isdigit()]
    if not parts:
        return call
    if len(parts) == 1:
        return parts[0]
    # PREFIX/CALL or CALL/PREFIX: the shorter part is the prefix
    a, b = parts[0], parts[1]
    return a if len(a) <= len(b) else b


def lookup(call: str) -> dict | None:
    call = (call or "").upper().strip()
    if not call:
        return None
    prefixes, exact, longest = _tables()
    if call in exact:
        return dict(exact[call])
    p = _prefix_part(call)
    for n in range(min(len(p), longest), 0, -1):
        hit = prefixes.get(p[:n])
        if hit:
            return dict(hit)
    return None


# ---------- updating the list ----------
def info() -> dict:
    """{date, countries, updated, checked}: the list's publication date and how many countries it has."""
    prefixes, _, _ = _tables()
    meta = db.get_setting("cty", {}) or {}
    date = meta.get("date") if path() != BUNDLED else None
    return {"date": date or BUNDLED_DATE, "countries": len({v["dxcc"] for v in prefixes.values()}),
            "updated": path() != BUNDLED, "checked": meta.get("checked")}


def _download(since: str | None) -> tuple[int, bytes, str | None]:
    """(HTTP status, body, Last-Modified); 304 when the list has not changed since `since`."""
    headers = dict(UA)
    if since:
        headers["If-Modified-Since"] = since
    try:
        with urllib.request.urlopen(urllib.request.Request(URL, headers=headers), timeout=30) as r:
            return r.status, r.read(3_000_000), r.headers.get("Last-Modified")
    except urllib.error.HTTPError as err:
        if err.code == 304:
            return 304, b"", since
        raise


def update() -> dict:
    """Fetch the newest Big CTY list; keep it only if it reads well. Returns info() plus `changed`."""
    with _lock:
        meta = db.get_setting("cty", {}) or {}
        status, body, modified = _download(meta.get("modified") if path() != BUNDLED else None)
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        changed = False
        if status != 304:
            try:
                text = body.decode("ascii")                     # Big CTY is plain ASCII
                prefixes, exact, _ = _parse(text)
                ok = len({v["dxcc"] for v in prefixes.values()}) >= 300 and exact
            except (ValueError, IndexError, csv.Error):
                ok = False
            if not ok:
                raise ValueError("The downloaded country list could not be read; the old one is kept")
            dest = db.db_path().parent / "cty.csv"
            changed = body != path().read_bytes()
            tmp = dest.with_suffix(".tmp")
            tmp.write_bytes(body)
            os.replace(tmp, dest)
            _load.cache_clear()
            when = email.utils.parsedate_to_datetime(modified) if modified else datetime.now(timezone.utc)
            meta.update(modified=modified, date=when.strftime("%Y-%m-%d"))
        meta["checked"] = now
        db.set_setting("cty", meta)
        return {**info(), "changed": changed}
