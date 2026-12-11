"""LY7LS logbook: FastAPI app serving a JSON API and the static single-page UI."""
import asyncio
import csv
import io
import json
import math
import re
import subprocess
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from . import tiles, adif, backup, cty, db, dxcluster, gitbackup, pskreporter, quick, search, wsjtx
from .bands import BAND_NAMES, BANDS, MODES, band_for_freq, default_rst

STATIC = Path(__file__).resolve().parent.parent / "static"
CALL_RE = re.compile(r"^[A-Z0-9]+(/[A-Z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_RE = re.compile(r"^\d{2}:\d{2}(:\d{2})?$")
GRID_RE = re.compile(r"[A-R]{2}\d{2}([A-X]{2})?")


@asynccontextmanager
async def lifespan(_app):
    db.init_db()

    async def daily_backups():
        while True:
            await asyncio.to_thread(backup.daily_if_due)
            await asyncio.to_thread(gitbackup.run, "hourly")     # commits only when something changed
            await asyncio.sleep(3600)

    task = asyncio.create_task(daily_backups())
    wsjtx.on_adif = log_from_wsjtx
    await wsjtx.start()
    yield
    task.cancel()
    await wsjtx.stop()


app = FastAPI(title="Logbook", lifespan=lifespan)


class GZipExceptTiles(GZipMiddleware):
    """Map tiles (PNG) are already compressed: send them as they are."""
    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/osm/"):
            return await self.app(scope, receive, send)
        return await super().__call__(scope, receive, send)


app.add_middleware(GZipExceptTiles, minimum_size=2000)


# ---------- models ----------
def _blank_to_none(v):
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


class LogbookIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    callsign: str
    operator: str | None = None
    my_name: str | None = None
    my_gridsquare: str | None = None
    my_city: str | None = None
    my_country: str | None = None
    my_dxcc: str | None = None
    my_cq_zone: str | None = None
    my_itu_zone: str | None = None
    my_state: str | None = None
    my_cnty: str | None = None
    my_rig: str | None = None
    my_antenna: str | None = None
    tx_pwr: str | None = None

    strip_blanks = field_validator("*", mode="before")(_blank_to_none)

    @field_validator("callsign")
    @classmethod
    def _call(cls, v):
        v = (v or "").upper()
        if not CALL_RE.match(v):
            raise ValueError("Callsign may contain only letters, digits and '/'")
        return v

    @field_validator("my_gridsquare")
    @classmethod
    def _grid(cls, v):
        return v.upper()[:2] + v.lower()[2:] if v else v


class QsoIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    call: str
    qso_date: str
    time_on: str
    qso_date_off: str | None = None
    time_off: str | None = None
    band: str | None = None
    band_rx: str | None = None
    freq: float | None = None
    freq_rx: float | None = None
    mode: str
    submode: str | None = None
    rst_sent: str | None = None
    rst_rcvd: str | None = None
    name: str | None = None
    qth: str | None = None
    gridsquare: str | None = None
    country: str | None = None
    dxcc: str | None = None
    cont: str | None = None
    cq_zone: str | None = None
    itu_zone: str | None = None
    state: str | None = None
    cnty: str | None = None
    iota: str | None = None
    rx_pwr: str | None = None
    comment: str | None = None
    notes: str | None = None
    station_callsign: str | None = None
    operator: str | None = None
    my_name: str | None = None
    my_gridsquare: str | None = None
    my_city: str | None = None
    my_country: str | None = None
    my_dxcc: str | None = None
    my_cq_zone: str | None = None
    my_itu_zone: str | None = None
    my_state: str | None = None
    my_cnty: str | None = None
    my_rig: str | None = None
    my_antenna: str | None = None
    tx_pwr: str | None = None
    qsl_sent: str | None = None
    qsl_rcvd: str | None = None
    qslsdate: str | None = None
    qslrdate: str | None = None
    qsl_via: str | None = None
    lotw_qsl_sent: str | None = None
    lotw_qsl_rcvd: str | None = None
    eqsl_qsl_sent: str | None = None
    eqsl_qsl_rcvd: str | None = None
    qrz_status: str | None = None
    qrz_upload_date: str | None = None

    strip_blanks = field_validator("*", mode="before")(_blank_to_none)

    @field_validator("call", "station_callsign")
    @classmethod
    def _call(cls, v):
        if v is None:
            return v
        v = v.upper()
        if not CALL_RE.match(v):
            raise ValueError("Callsign may contain only letters, digits and '/'")
        return v

    @field_validator("qso_date", "qso_date_off", "qslsdate", "qslrdate", "qrz_upload_date")
    @classmethod
    def _date(cls, v):
        if v and not DATE_RE.match(v):
            raise ValueError("Use YYYY-MM-DD")
        return v

    @field_validator("time_on", "time_off")
    @classmethod
    def _time(cls, v):
        if v and not TIME_RE.match(v):
            raise ValueError("Use HH:MM or HH:MM:SS (UTC)")
        return v

    @field_validator("mode", "submode", "cont", "state")
    @classmethod
    def _upper(cls, v):
        return v.upper() if v else v

    @field_validator("gridsquare", "my_gridsquare")
    @classmethod
    def _grid(cls, v):
        return v.upper()[:2] + v.lower()[2:] if v else v

    @field_validator("band", "band_rx")
    @classmethod
    def _band(cls, v):
        if v and v.lower() not in BAND_NAMES:
            raise ValueError(f"Unknown band {v}")
        return v.lower() if v else v


class IdList(BaseModel):
    ids: list[int]


# ---------- helpers ----------
def _logbook(con, lb_id: int) -> dict:
    r = con.execute("SELECT * FROM logbooks WHERE id=?", (lb_id,)).fetchone()
    if not r:
        raise HTTPException(404, "Logbook not found")
    return dict(r)


def _prepare_qso(q: QsoIn, lb: dict) -> dict:
    d = q.model_dump()
    if not d["band"]:
        d["band"] = band_for_freq(d["freq"])
    if not d["band"]:
        raise HTTPException(422, "Give a band, or a frequency inside an amateur band")
    if d["freq"] is not None:
        fb = band_for_freq(d["freq"])
        if fb is None:
            raise HTTPException(422, f"Frequency {d['freq']} MHz is outside the amateur bands")
        if fb != d["band"]:
            raise HTTPException(422, f"Frequency {d['freq']} MHz is not in the {d['band']} band")
    for f in ("rst_sent", "rst_rcvd"):
        d[f] = d[f] or default_rst(d["mode"])
    # country, continent and zones from the callsign, where the QSO does not say
    ent = cty.lookup(d["call"])
    if ent:
        for k in ("country", "dxcc", "cont", "cq_zone", "itu_zone"):
            if not d.get(k):
                d[k] = ent[k]
    # fill station snapshot from logbook defaults
    d["station_callsign"] = d["station_callsign"] or lb["callsign"]
    for f in db.STATION_FIELDS:
        if f != "station_callsign" and not d.get(f):
            d[f] = lb.get(f)
    if len(d["time_on"]) == 5:
        d["time_on"] += ":00"
    d["dupe_key"] = db.dupe_key(d)
    return d


SORTABLE = {"date": "qso_date {d}, time_on {d}", "call": "call {d}", "band": "band {d}",
            "mode": "mode {d}", "freq": "freq {d}", "country": "country {d}", "name": "name {d}",
            "grid": "gridsquare {d}"}


# ---------- routes ----------
@app.get("/api/meta")
def meta():
    return {"bands": [{"name": n, "lo": lo, "hi": hi} for n, lo, hi in BANDS], "modes": MODES}


@app.get("/api/logbooks")
def list_logbooks():
    """All logbooks, primary first; `primary` and `active` mark the home log and the one in use."""
    with db.connect() as con:
        rows = con.execute(
            "SELECT l.*, (SELECT count(*) FROM qsos q WHERE q.logbook_id=l.id) AS qso_count "
            "FROM logbooks l ORDER BY l.id").fetchall()
        pid, aid = db.logbook_roles(con)
    out = [{**dict(r), "primary": r["id"] == pid, "active": r["id"] == aid} for r in rows]
    return sorted(out, key=lambda x: not x["primary"])


@app.post("/api/logbooks", status_code=201)
def create_logbook(lb: LogbookIn):
    """A new logbook is put in use at once; the first one ever made is the primary."""
    d = lb.model_dump()
    with db.connect() as con:
        first = db.logbook_roles(con)[0] is None
        cur = con.execute(
            f"INSERT INTO logbooks ({', '.join(d)}) VALUES ({', '.join('?' * len(d))})",
            list(d.values()))
        new = _logbook(con, cur.lastrowid)
    if first:
        db.set_setting("primary_logbook", new["id"])
    db.set_setting("active_logbook", new["id"])
    return new


@app.post("/api/logbooks/{lb_id}/activate")
def activate_logbook(lb_id: int):
    with db.connect() as con:
        _logbook(con, lb_id)
    db.set_setting("active_logbook", lb_id)
    return list_logbooks()


class MergeIn(BaseModel):
    into: int


@app.post("/api/logbooks/{lb_id}/merge")
def merge_logbook(lb_id: int, body: MergeIn, tasks: BackgroundTasks):
    """Move a temporary logbook's QSOs into another logbook (normally the primary). QSOs already there
    (same call, date, time, band, mode) are dropped.
    The emptied logbook is deleted. A backup is made first."""
    with db.connect() as con:
        src, dst = _logbook(con, lb_id), _logbook(con, body.into)
        if lb_id == db.logbook_roles(con)[0]:
            raise HTTPException(409, "The primary logbook cannot be merged into another one")
        if lb_id == body.into:
            raise HTTPException(409, "Choose another logbook to merge into")
    backup.create("before-merge")
    gitbackup.commit_now("before merge")
    tasks.add_task(gitbackup.run, "after merge")                 # the primary has new QSOs
    moved = dupes = 0
    with db.connect() as con:
        have = {r[0] for r in con.execute("SELECT dupe_key FROM qsos WHERE logbook_id=?", (dst["id"],))}
        note = src["name"]                       # moved QSOs remember where they came from (private notes)
        for q in con.execute("SELECT id, dupe_key, notes FROM qsos WHERE logbook_id=?", (lb_id,)).fetchall():
            if q["dupe_key"] in have:
                con.execute("DELETE FROM qsos WHERE id=?", (q["id"],))
                dupes += 1
            else:
                c = q["notes"] or ""
                c = c if note in c else f"{c}; {note}" if c else note
                con.execute("UPDATE qsos SET logbook_id=?, notes=?, updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') "
                            "WHERE id=?", (dst["id"], c, q["id"]))
                have.add(q["dupe_key"])
                moved += 1
        con.execute("DELETE FROM logbooks WHERE id=?", (lb_id,))
    db.set_setting("active_logbook", dst["id"])
    return {"moved": moved, "dupes": dupes,
            "from": src["name"], "into": dst["name"]}


# program preferences (all off until switched on in Settings): check_others = look the call up in the other
# logbooks too; spots = DX cluster tab (DXSummit); heard = who heard me (PSKReporter), tab and map layer
PREFS = ("check_others", "spots", "heard")


class PrefsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check_others: bool | None = None
    spots: bool | None = None
    heard: bool | None = None


@app.get("/api/prefs")
def get_prefs():
    return {k: bool(db.get_setting(k, False)) for k in PREFS}


@app.put("/api/prefs")
def put_prefs(p: PrefsIn):
    for k, v in p.model_dump(exclude_none=True).items():
        db.set_setting(k, v)
    return get_prefs()


def _need_pref(key: str, what: str) -> None:
    """Online features ask nothing from the internet until switched on."""
    if not db.get_setting(key, False):
        raise HTTPException(409, f"{what} is switched off: switch it on in Settings → Online")


@app.get("/api/logbooks/{lb_id}")
def get_logbook(lb_id: int):
    with db.connect() as con:
        return _logbook(con, lb_id)


@app.put("/api/logbooks/{lb_id}")
def update_logbook(lb_id: int, lb: LogbookIn):
    d = lb.model_dump()
    with db.connect() as con:
        _logbook(con, lb_id)
        con.execute(f"UPDATE logbooks SET {', '.join(f'{k}=?' for k in d)} WHERE id=?",
                    [*d.values(), lb_id])
        return _logbook(con, lb_id)


@app.delete("/api/logbooks/{lb_id}", status_code=204)
def delete_logbook(lb_id: int, tasks: BackgroundTasks):
    with db.connect() as con:
        _logbook(con, lb_id)
        if lb_id == db.logbook_roles(con)[0] and con.execute("SELECT count(*) FROM logbooks").fetchone()[0] > 1:
            raise HTTPException(409, "Merge or delete the temporary logbooks before deleting the primary one")
    backup.create("before-delete")
    if gitbackup.commit_now("before delete"):
        tasks.add_task(gitbackup.run, "before delete")       # push after the answer is sent
    with db.connect() as con:
        con.execute("DELETE FROM logbooks WHERE id=?", (lb_id,))


class Filters:
    """Query-string filters shared by the log list and the exports."""

    def __init__(self, q: str | None = None, band: str | None = None, mode: str | None = None,
                 date_from: str | None = None, date_to: str | None = None,
                 qrz: Literal["confirmed", "sent", "none"] | None = None, call: str | None = None):
        self.q, self.band, self.mode, self.call = q, band, mode, call
        self.date_from, self.date_to, self.qrz = date_from, date_to, qrz

    def where(self, lb_id: int) -> tuple[str, list]:
        where, args = ["logbook_id=?"], [lb_id]
        if self.q and (found := search.where(self.q)):
            where.append(found[0]); args += found[1]
        if self.call:
            where.append("call=?"); args.append(self.call.strip().upper())
        if self.band:
            where.append("band=?"); args.append(self.band.lower())
        if self.mode:
            where.append("mode=?"); args.append(self.mode.upper())
        if self.date_from:
            where.append("qso_date>=?"); args.append(self.date_from)
        if self.date_to:
            where.append("qso_date<=?"); args.append(self.date_to)
        if self.qrz == "none":
            where.append("qrz_status IS NULL")
        elif self.qrz:
            where.append("qrz_status=?"); args.append(self.qrz)
        return " AND ".join(where), args


@app.get("/api/logbooks/{lb_id}/qsos")
def list_qsos(
    lb_id: int,
    f: Filters = Depends(),
    sort: str = "date",
    dir: Literal["asc", "desc"] = "desc",
    page: int = Query(1, ge=1),
    per_page: int = Query(50, ge=1, le=1000),
):
    w, args = f.where(lb_id)
    order = SORTABLE.get(sort, SORTABLE["date"]).format(d=dir.upper())
    with db.connect() as con:
        _logbook(con, lb_id)
        total = con.execute(f"SELECT count(*) FROM qsos WHERE {w}", args).fetchone()[0]
        rows = con.execute(
            f"SELECT * FROM qsos WHERE {w} ORDER BY {order}, id {dir.upper()} LIMIT ? OFFSET ?",
            [*args, per_page, (page - 1) * per_page]).fetchall()
    return {"total": total, "page": page, "per_page": per_page,
            "items": [dict(r) for r in rows]}


@app.get("/api/logbooks/{lb_id}/callinfo")
def callinfo(lb_id: int, call: str, exclude: int | None = None):
    """Country of a callsign and earlier QSOs with it, for the QSO editor."""
    call = call.strip().upper()
    with db.connect() as con:
        _logbook(con, lb_id)
        rows = con.execute(
            "SELECT id, qso_date, time_on, band, mode, name, qth, gridsquare, qrz_status FROM qsos "
            "WHERE logbook_id=? AND call=? AND id IS NOT ? ORDER BY qso_date DESC, time_on DESC LIMIT 6",
            (lb_id, call, exclude)).fetchall()
        count = con.execute("SELECT count(*) FROM qsos WHERE logbook_id=? AND call=? AND id IS NOT ?",
                            (lb_id, call, exclude)).fetchone()[0]
        others: dict[int, dict] = {}
        if db.get_setting("check_others", False, con):       # the same call in the other logbooks, primary first
            pid = db.logbook_roles(con)[0]
            for r in con.execute(
                    "SELECT q.logbook_id, l.name AS logbook, q.qso_date, q.time_on, q.band, q.mode, q.name, q.qth, "
                    "q.gridsquare, q.qrz_status FROM qsos q JOIN logbooks l ON l.id=q.logbook_id "
                    "WHERE q.call=? AND q.logbook_id<>? ORDER BY q.qso_date DESC, q.time_on DESC", (call, lb_id)):
                o = others.setdefault(r["logbook_id"], {"logbook": r["logbook"], "primary": r["logbook_id"] == pid,
                                                        "count": 0, "previous": []})
                o["count"] += 1
                if not o["previous"]:                           # only the newest one is shown
                    o["previous"].append({k: r[k] for k in r.keys() if k not in ("logbook_id", "logbook")})
        others = sorted(others.values(), key=lambda o: not o["primary"])
    ent = cty.lookup(call) if CALL_RE.match(call) else None
    return {"call": call, "entity": ent, "count": count, "previous": [dict(r) for r in rows], "others": others}


def grid_center(grid: str | None) -> tuple[float, float] | None:
    """Maidenhead locator -> (lat, lon) of its centre: the 6-character square if given, else the 4-character one."""
    m = GRID_RE.match((grid or "").strip().upper())
    if not m:
        return None
    g = m[0]
    lon = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2
    lat = (ord(g[1]) - 65) * 10 - 90 + int(g[3])
    if len(g) == 6:
        return lat + (ord(g[5]) - 65 + .5) * (1 / 24), lon + (ord(g[4]) - 65 + .5) * (2 / 24)
    return lat + .5, lon + 1


@app.get("/api/logbooks/{lb_id}/map")
def qso_map(lb_id: int, band: str | None = None, mode: str | None = None):
    """QSOs grouped by 4-character grid square; QSOs without a grid are placed at their country."""
    f = Filters(band=band, mode=mode)
    w, args = f.where(lb_id)
    with db.connect() as con:
        _logbook(con, lb_id)
        rows = con.execute(f"SELECT call, gridsquare, country, band, mode FROM qsos WHERE {w} "
                           "ORDER BY qso_date DESC, time_on DESC", args).fetchall()
    spots: dict[str, dict] = {}
    for r in rows:
        grid = (r["gridsquare"] or "")[:4].upper()
        pos = grid_center(grid)
        on_grid = bool(pos)
        if pos:
            key, label, search = f"g:{grid}", grid, grid
        else:
            ent = cty.lookup(r["call"])
            if not ent:
                continue
            pos, key, label = (ent["lat"], ent["lon"]), f"c:{ent['country']}", ent["country"]
            search = r["country"] or ent["country"]
        s_ = spots.setdefault(key, {"label": label, "search": search, "lat": round(pos[0], 3),
                                    "lon": round(pos[1], 3), "grid": on_grid,
                                    "count": 0, "calls": [], "bands": [], "modes": []})
        s_["count"] += 1
        for k, v in (("bands", r["band"]), ("modes", r["mode"])):
            if v and v not in s_[k]:
                s_[k].append(v)
        s_.setdefault("_all", set()).add(r["call"])
        if r["call"] not in s_["calls"] and len(s_["calls"]) < 8:
            s_["calls"].append(r["call"])
    for s_ in spots.values():
        s_["stations"] = len(s_.pop("_all"))
    return {"spots": sorted(spots.values(), key=lambda x: x["count"]),
            "qsos": len(rows), "placed": sum(x["count"] for x in spots.values())}


@app.get("/api/logbooks/{lb_id}/heard")
def heard_me(lb_id: int, hours: int = 1):
    """Stations that heard the logbook callsign (PSKReporter), within the last 1 to 24 hours, placed on the map."""
    _need_pref("heard", "Who heard me")
    with db.connect() as con:
        lb = _logbook(con, lb_id)
    data = pskreporter.heard(lb["callsign"])
    since = time.time() - max(1, min(hours, 24)) * 3600
    home = grid_center(lb.get("my_gridsquare"))
    out = []
    for r in data["reports"]:
        pos = grid_center(r["grid"])
        if r["time"] < since or not pos:
            continue
        km = round(_km(home, pos)) if home else None
        ent = cty.lookup(r["call"].split("-")[0])
        out.append({**r, "country": ent["country"] if ent else r["country"],
                    "lat": round(pos[0], 3), "lon": round(pos[1], 3), "km": km})
    return {"call": lb["callsign"], "reports": out, "fetched": data["fetched"], "error": data["error"]}


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (*a, *b))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


# ---------- import / export ----------
def _insert(con, d: dict) -> int:
    return con.execute(f"INSERT INTO qsos ({', '.join(d)}) VALUES ({', '.join('?' * len(d))})",
                       list(d.values())).lastrowid


def _error_text(e: Exception) -> str:
    if isinstance(e, ValidationError):
        err = e.errors()[0]
        return f"{err['loc'][-1] if err['loc'] else ''}: {err['msg'].removeprefix('Value error, ')}"
    if isinstance(e, HTTPException):
        return e.detail if isinstance(e.detail, str) else str(e.detail)
    return str(e)


def _from_adif(rec: dict, lb: dict) -> dict:
    """One ADIF record -> QSO row for logbook lb; ValidationError / HTTPException when it cannot be logged."""
    q, extra = adif.to_qso(rec)
    d = _prepare_qso(QsoIn(**{k: v for k, v in q.items() if k in QsoIn.model_fields}), lb)
    d["extra"] = json.dumps(extra, ensure_ascii=False) if extra else None
    d["logbook_id"] = lb["id"]
    return d


@app.post("/api/logbooks/{lb_id}/import/adif")
async def import_adif(lb_id: int, request: Request, tasks: BackgroundTasks, dry_run: bool = True):
    """Body: the raw .adi file. dry_run=true only checks it; false imports (after a backup)."""
    raw = await request.body()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    records = adif.parse(text)
    if not records:
        raise HTTPException(422, "No QSO records found. Choose an ADIF file (.adi).")
    with db.connect() as con:
        lb = _logbook(con, lb_id)
        seen = {r[0] for r in con.execute("SELECT dupe_key FROM qsos WHERE logbook_id=?", (lb_id,))}
        new, dupes, errors = [], 0, []
        for i, rec in enumerate(records, 1):
            try:
                d = _from_adif(rec, lb)
            except (ValidationError, HTTPException) as e:
                errors.append({"record": i, "call": (rec.get("call") or "").upper(),
                               "date": adif.to_qso(rec)[0].get("qso_date"), "message": _error_text(e)})
                continue
            if d["dupe_key"] in seen:
                dupes += 1
                continue
            seen.add(d["dupe_key"])
            new.append(d)
        result = {"records": len(records), "new": len(new), "duplicates": dupes,
                  "error_count": len(errors), "errors": errors[:50], "imported": 0,
                  "preview": [{k: d.get(k) for k in ("call", "qso_date", "time_on", "band", "mode")}
                              for d in new[:5]]}
        if dry_run or not new:
            return result
    result["backup"] = backup.create("before-import")["file"]
    if gitbackup.commit_now("before import"):
        tasks.add_task(gitbackup.run, "before import")
    with db.connect() as con:
        for d in new:
            _insert(con, d)
    result["imported"] = len(new)
    return result


# ---------- WSJT-X (app/wsjtx.py) ----------
def log_from_wsjtx(text: str) -> dict:
    """A QSO logged in WSJT-X (its ADIF text) -> the logbook in use. ValueError for a dupe or a bad record."""
    recs = adif.parse(text)
    if not recs:
        raise ValueError("WSJT-X sent no QSO")
    with db.connect() as con:
        in_use = db.logbook_roles(con)[1]
        if in_use is None:
            raise ValueError("No logbook yet: create one in Settings")
        lb = _logbook(con, in_use)
        try:
            d = _from_adif(recs[0], lb)
        except (ValidationError, HTTPException) as e:
            raise ValueError(f"QSO with {(recs[0].get('call') or '?').upper()} not logged: {_error_text(e)}")
        if con.execute("SELECT 1 FROM qsos WHERE logbook_id=? AND dupe_key=?", (lb["id"], d["dupe_key"])).fetchone():
            raise ValueError(f"{d['call']} at {d['time_on'][:5]} is already in “{lb['name']}”")
        return {**_qso(con, _insert(con, d)), "logbook": lb["name"]}


class WsjtxConfig(BaseModel):
    enabled: bool = False
    port: int = Field(2237, ge=1024, le=65535)


@app.get("/api/wsjtx")
def wsjtx_get():
    return wsjtx.view()


@app.put("/api/wsjtx")
async def wsjtx_save(body: WsjtxConfig):
    db.set_setting(wsjtx.KEY, body.model_dump())
    await wsjtx.start()
    return wsjtx.view()


def _export_rows(lb_id: int, f: Filters) -> tuple[dict, list[dict]]:
    w, args = f.where(lb_id)
    with db.connect() as con:
        lb = _logbook(con, lb_id)
        rows = con.execute(f"SELECT * FROM qsos WHERE {w} ORDER BY qso_date, time_on, id", args).fetchall()
    return lb, [dict(r) for r in rows]


def _filename(lb: dict, ext: str, tag: str = "") -> str:
    call = lb["callsign"].replace("/", "_")
    return f"{call}{'-' + tag if tag else ''}-{datetime.now(timezone.utc):%Y%m%d}.{ext}"


@app.get("/api/logbooks/{lb_id}/export.adi")
def export_adif(lb_id: int, f: Filters = Depends(), for_qrz: bool = False):
    """ADIF of the filtered QSOs. for_qrz: file to upload to QRZ (no private notes);
    the QSO ids are returned in X-Qso-Ids so the client can mark exactly these as uploaded."""
    lb, rows = _export_rows(lb_id, f)
    headers = {"Content-Disposition": f'attachment; filename="{_filename(lb, "adi", "qrz" if for_qrz else "")}"',
               "X-Qso-Count": str(len(rows))}
    if for_qrz:
        headers["X-Qso-Ids"] = ",".join(str(r["id"]) for r in rows)
    return Response(adif.write(rows, for_qrz=for_qrz), media_type="text/plain; charset=utf-8", headers=headers)


@app.get("/api/logbooks/{lb_id}/export.csv")
def export_csv(lb_id: int, f: Filters = Depends()):
    lb, rows = _export_rows(lb_id, f)
    buf = io.StringIO()
    cols = list(db.QSO_FIELDS)
    w = csv.writer(buf)
    w.writerow(cols)
    for r in rows:
        w.writerow(["" if r[c] is None else r[c] for c in cols])
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{_filename(lb, "csv")}"',
                             "X-Qso-Count": str(len(rows))})


@app.post("/api/logbooks/{lb_id}/qrz/mark-uploaded")
def mark_uploaded(lb_id: int, body: IdList):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with db.connect() as con:
        _logbook(con, lb_id)
        n = 0
        for i in range(0, len(body.ids), 500):
            chunk = body.ids[i:i + 500]
            n += con.execute(
                f"UPDATE qsos SET qrz_status='sent', qrz_upload_date=?, "
                f"updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') "
                f"WHERE logbook_id=? AND qrz_status IS NULL AND id IN ({','.join('?' * len(chunk))})",
                [today, lb_id, *chunk]).rowcount
    return {"marked": n}


# ---------- backups ----------
@app.get("/api/backups")
def list_backups():
    return backup.listing()


@app.post("/api/backups", status_code=201)
def create_backup():
    return backup.create("manual")


class GitBackupConfig(BaseModel):
    enabled: bool = False
    remote: str = ""


@app.get("/api/git-backup")
def git_backup_get():
    return gitbackup.view()


@app.put("/api/git-backup")
def git_backup_save(body: GitBackupConfig):
    """Save the settings; when switched on, back up (and push) right away so problems show at once."""
    try:
        cfg = gitbackup.save(body.model_dump())
    except ValueError as err:
        raise HTTPException(422, str(err))
    if cfg["enabled"]:
        gitbackup.run("settings saved")
    return gitbackup.view()


@app.post("/api/git-backup/run")
def git_backup_run():
    if not gitbackup.config()["enabled"]:
        raise HTTPException(409, "Git backup is switched off")
    gitbackup.run("manual")
    return gitbackup.view()


@app.post("/api/git-backup/key")
def git_backup_new_key():
    """A new access key (SSH deploy key); only its public half is ever shown."""
    try:
        gitbackup.create_key()
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as err:
        raise HTTPException(500, str(err))
    return gitbackup.view()


@app.get("/api/logbooks/{lb_id}/summary")
def summary(lb_id: int):
    """Counts for sidebar facets and the dashboard."""
    with db.connect() as con:
        _logbook(con, lb_id)
        one = lambda sql: con.execute(sql, (lb_id,)).fetchone()[0]
        grp = lambda col: con.execute(
            f"SELECT {col} k, count(*) n FROM qsos WHERE logbook_id=? GROUP BY k ORDER BY n DESC",
            (lb_id,)).fetchall()
        total = one("SELECT count(*) FROM qsos WHERE logbook_id=?")
        out = {
            "total": total,
            "calls": one("SELECT count(DISTINCT call) FROM qsos WHERE logbook_id=?"),
            "countries": one("SELECT count(DISTINCT country) FROM qsos WHERE logbook_id=? AND country IS NOT NULL"),
            "modes": [{"mode": r["k"], "count": r["n"]} for r in grp("mode")],
            "years": sorted(({"year": r["k"], "count": r["n"]} for r in grp("substr(qso_date,1,4)")),
                            key=lambda x: x["year"], reverse=True),
            "qrz": {r["k"] or "none": r["n"] for r in grp("qrz_status")},
            "months": [{"month": r["k"], "count": r["n"]} for r in con.execute(
                "SELECT substr(qso_date,1,7) k, count(*) n FROM qsos WHERE logbook_id=? "
                "GROUP BY k ORDER BY k DESC LIMIT 12", (lb_id,)).fetchall()][::-1],
            "recent": [dict(r) for r in con.execute(
                "SELECT id, call, qso_date, time_on, band, mode, name, country FROM qsos "
                "WHERE logbook_id=? ORDER BY qso_date DESC, time_on DESC, id DESC LIMIT 8",
                (lb_id,)).fetchall()],
        }
        bands = grp("band")
    order = {b: i for i, b in enumerate(BAND_NAMES)}
    out["bands"] = sorted(({"band": r["k"], "count": r["n"]} for r in bands),
                          key=lambda x: order.get(x["band"], 99))
    return out


@app.post("/api/logbooks/{lb_id}/qsos", status_code=201)
def create_qso(lb_id: int, q: QsoIn, allow_dupe: bool = False):
    with db.connect() as con:
        lb = _logbook(con, lb_id)
        d = _prepare_qso(q, lb)
        if not allow_dupe:
            dup = con.execute("SELECT id FROM qsos WHERE logbook_id=? AND dupe_key=?",
                              (lb_id, d["dupe_key"])).fetchone()
            if dup:
                raise HTTPException(409, {"message": "This QSO is already in the log",
                                          "id": dup["id"]})
        d["logbook_id"] = lb_id
        return _qso(con, _insert(con, d))


class QuickIn(BaseModel):
    text: str
    last: dict | None = None      # this browser's last QSO: freq, band, mode


@app.post("/api/logbooks/{lb_id}/qsos/quick", status_code=201)
def quick_qso(lb_id: int, body: QuickIn, allow_dupe: bool = False):
    """One-line entry (see app/quick.py). Missing frequency, band and mode come from this browser's last QSO,
    else the newest QSO in the log; name, QTH and grid from the last QSO with this call; date and time: now."""
    try:
        d = quick.parse(body.text)
    except ValueError as err:
        raise HTTPException(422, str(err))
    with db.connect() as con:
        _logbook(con, lb_id)
        newest = con.execute("SELECT freq, band, mode FROM qsos WHERE logbook_id=? "
                             "ORDER BY qso_date DESC, time_on DESC, id DESC LIMIT 1", (lb_id,)).fetchone()
        before = con.execute("SELECT name, qth, gridsquare FROM qsos WHERE logbook_id=? AND call=? "
                             "ORDER BY qso_date DESC, time_on DESC, id DESC LIMIT 1", (lb_id, d["call"])).fetchone()
        if not before and db.get_setting("check_others", False, con):
            before = con.execute("SELECT name, qth, gridsquare FROM qsos WHERE call=? "
                                 "ORDER BY qso_date DESC, time_on DESC, id DESC LIMIT 1", (d["call"],)).fetchone()
    last = {k: v for k, v in (body.last or {}).items() if k in ("freq", "band", "mode") and v} or \
        (dict(newest) if newest else {})
    if "freq" not in d and "band" not in d:
        d["freq"], d["band"] = last.get("freq"), last.get("band")
    d.setdefault("mode", last.get("mode"))
    if not d["mode"]:
        raise HTTPException(422, "Give the mode too (cw, ssb, ft8, …): there is no earlier QSO to copy it from")
    if not d.get("freq") and not d.get("band"):
        raise HTTPException(422, "Give the frequency (14.074) or band (20m): there is no earlier QSO to copy it from")
    for k in ("name", "qth", "gridsquare"):
        if before and before[k] and k not in d:
            d[k] = before[k]
    now = datetime.now(timezone.utc)
    try:
        q = QsoIn(**{k: v for k, v in d.items() if v is not None},
                  qso_date=now.strftime("%Y-%m-%d"), time_on=now.strftime("%H:%M"))
    except ValidationError as err:
        raise HTTPException(422, "; ".join(e["msg"].removeprefix("Value error, ") for e in err.errors()))
    return create_qso(lb_id, q, allow_dupe)


def _qso(con, qso_id: int) -> dict:
    r = con.execute("SELECT * FROM qsos WHERE id=?", (qso_id,)).fetchone()
    if not r:
        raise HTTPException(404, "QSO not found")
    return dict(r)


@app.get("/api/qsos/{qso_id}")
def get_qso(qso_id: int):
    with db.connect() as con:
        return _qso(con, qso_id)


@app.put("/api/qsos/{qso_id}")
def update_qso(qso_id: int, q: QsoIn):
    with db.connect() as con:
        old = _qso(con, qso_id)
        # fields the client did not send (e.g. not shown in the form) keep their stored value
        merged = {k: old[k] for k in QsoIn.model_fields if old.get(k) is not None}
        sent = q.model_dump(exclude_unset=True)
        if "freq" in sent and "band" not in sent:
            merged.pop("band", None)          # band follows the new frequency
        merged.update(sent)
        d = _prepare_qso(QsoIn(**merged), _logbook(con, old["logbook_id"]))
        con.execute(
            f"UPDATE qsos SET {', '.join(f'{k}=?' for k in d)}, "
            "updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?",
            [*d.values(), qso_id])
        return _qso(con, qso_id)


@app.delete("/api/qsos/{qso_id}", status_code=204)
def delete_qso(qso_id: int):
    with db.connect() as con:
        _qso(con, qso_id)
        con.execute("DELETE FROM qsos WHERE id=?", (qso_id,))


@app.post("/api/qsos/delete")
def bulk_delete(body: IdList):
    with db.connect() as con:
        n = con.executemany("DELETE FROM qsos WHERE id=?", [(i,) for i in body.ids]).rowcount
    return {"deleted": n}


@app.get("/api/countries")
def countries_info():
    return cty.info()


@app.post("/api/countries/update")
def countries_update():
    """Download the newest Big CTY country list (country-files.com) and use it from now on."""
    try:
        return cty.update()
    except OSError as err:
        raise HTTPException(502, f"country-files.com not reachable ({type(err).__name__}); the old list is kept")
    except ValueError as err:
        raise HTTPException(502, str(err))


@app.get("/api/logbooks/{lb_id}/spots")
def dx_spots(lb_id: int):
    """Latest DX cluster spots, each marked against this log: new country, new band, or call worked before."""
    _need_pref("spots", "DX spots")
    data = dxcluster.latest()
    with db.connect() as con:
        _logbook(con, lb_id)
        rows = con.execute("SELECT DISTINCT call, country, band FROM qsos WHERE logbook_id=?", (lb_id,)).fetchall()
    calls = {r["call"] for r in rows}
    countries = {r["country"] for r in rows if r["country"]}
    slots = {(r["country"], r["band"]) for r in rows if r["country"]}
    out = []
    for sp in data["spots"]:
        ent = cty.lookup(sp["call"]) if CALL_RE.match(sp["call"]) else None
        country = ent["country"] if ent else sp["dx_country"]
        if country and country not in countries:
            need = "country"
        elif country and sp["band"] and (country, sp["band"]) not in slots:
            need = "band"
        else:
            need = ""
        out.append({**{k: v for k, v in sp.items() if k != "dx_country"}, "country": country,
                    "need": need, "worked": sp["call"] in calls})
    return {"spots": out, "source": dxcluster.SOURCE, "fetched": data.get("fetched"), "error": data.get("error")}


@app.get("/osm/{z}/{x}/{y}.png")
def osm_tile_get(z: int, x: int, y: int):
    row = tiles.osm_get(z, x, y)
    if not row:
        return Response(status_code=204, headers={"Cache-Control": "no-store"})
    left = int(row[1] - time.time())
    # while the tile is valid the browser keeps its own copy, so panning back costs no request at all
    cache = f"private, max-age={left}" if left > 0 else "no-cache"
    return Response(row[0], media_type="image/png",
                    headers={"Cache-Control": cache, "X-Tile-Expires": str(int(row[1] * 1000))})


@app.put("/osm/{z}/{x}/{y}.png", status_code=204)
async def osm_tile_put(z: int, x: int, y: int, request: Request):
    try:
        expires = float(request.headers.get("X-Tile-Expires", 0)) / 1000
        tiles.osm_put(z, x, y, await request.body(), expires)
    except ValueError as err:
        raise HTTPException(422, str(err))


@app.get("/api/map-cache")
def map_cache():
    return tiles.stats()


class AppFiles(StaticFiles):
    """The page's own code is checked again on every load (a cheap 304 when unchanged), so an update shows at
    once; flags, fonts and Leaflet change rarely and are cached as usual."""
    def file_response(self, full_path, *args, **kwargs):
        r = super().file_response(full_path, *args, **kwargs)
        if str(full_path).endswith((".js", ".css", ".html")):
            r.headers["Cache-Control"] = "no-cache"
        return r


app.mount("/static", AppFiles(directory=STATIC), name="static")


OWN_FILES = ("app.css", "app.js", "osm-cache.js")


@app.get("/")
def index():
    """The page, with each of its own files linked as file?v=<change time>: a changed file gets a new address,
    so no browser (Chrome on a phone reloads only the page itself) keeps using an old copy."""
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    for name in OWN_FILES:
        v = int((STATIC / name).stat().st_mtime)
        html = html.replace(f'"/static/{name}"', f'"/static/{name}?v={v}"')
    return Response(html, media_type="text/html; charset=utf-8", headers={"Cache-Control": "no-cache"})
