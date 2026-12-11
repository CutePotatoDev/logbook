"""ADIF (.adi) reading and writing, mapped to the logbook's column names.

Dates are stored as YYYY-MM-DD and times as HH:MM:SS; ADIF uses YYYYMMDD and HHMM[SS].
Fields the logbook has no column for are kept in `extra` (JSON) and written back on export.
"""
import json
import re
from datetime import datetime, timezone

from .db import QSO_FIELDS

TAG = re.compile(r"<([A-Za-z0-9_]+)(?::(\d+))?(?::[A-Za-z])?>", re.S)

DATE_FIELDS = {"qso_date", "qso_date_off", "qslsdate", "qslrdate"}
TIME_FIELDS = {"time_on", "time_off"}
# logbook columns that are not ADIF fields (handled separately)
LOCAL_ONLY = {"qrz_status", "qrz_upload_date"}
ADIF_COLUMNS = [f for f in QSO_FIELDS if f not in LOCAL_ONLY]


def parse(text: str) -> list[dict]:
    """Return one dict per record, field names lowercased, raw string values."""
    # skip the header: everything before <eoh>, if the file has one
    m = re.search(r"<eoh>", text, re.I)
    pos = m.end() if m else 0
    if not m and not text.lstrip().startswith("<"):
        pos = text.find("<")  # header text without <eoh> is not valid, but tolerate leading junk
        pos = max(pos, 0)
    records, cur = [], {}
    while True:
        m = TAG.search(text, pos)
        if not m:
            break
        name, length = m.group(1).lower(), m.group(2)
        pos = m.end()
        if name == "eor":
            if cur:
                records.append(cur)
            cur = {}
            continue
        if name == "eoh":
            cur = {}
            continue
        if length is None:
            continue
        n = int(length)
        value = text[pos:pos + n]
        if not value.isascii():
            # spec counts characters, but many programs count UTF-8 bytes: pick the reading
            # that ends where the next tag (or whitespace) begins
            by_bytes = text[pos:pos + n].encode("utf-8")[:n].decode("utf-8", "ignore")
            def ends_clean(v):
                rest = text[pos + len(v):pos + len(v) + 1]
                return rest in ("", "<") or rest.isspace()
            if ends_clean(by_bytes) and (not ends_clean(value) or value != value.rstrip()):
                value = by_bytes
        cur[name] = value
        pos += len(value)
    if cur:  # last record without <eor>
        records.append(cur)
    return records


def _date_in(v: str) -> str | None:
    v = v.strip()
    if re.fullmatch(r"\d{8}", v):
        return f"{v[:4]}-{v[4:6]}-{v[6:]}"
    return v or None


def _time_in(v: str) -> str | None:
    v = v.strip().replace(":", "")
    if re.fullmatch(r"\d{4}", v):
        return f"{v[:2]}:{v[2:]}:00"
    if re.fullmatch(r"\d{6}", v):
        return f"{v[:2]}:{v[2:4]}:{v[4:]}"
    return v or None


def to_qso(rec: dict) -> dict:
    """ADIF record -> QsoIn-shaped dict (+ 'extra' for unknown fields)."""
    q, extra = {}, {}
    for k, v in rec.items():
        if k in DATE_FIELDS:
            q[k] = _date_in(v)
        elif k in TIME_FIELDS:
            q[k] = _time_in(v)
        elif k in ("freq", "freq_rx"):
            try:
                q[k] = float(v)
            except ValueError:
                q[k] = None
        elif k in ADIF_COLUMNS:
            q[k] = v.strip() or None
        else:
            extra[k] = v
    # QRZ status: QRZ's own export marks confirmations with APP_QRZLOG_STATUS=C
    if extra.get("app_qrzlog_status", "").upper() == "C":
        q["qrz_status"] = "confirmed"
    elif extra.get("qrzcom_qso_upload_status", "").upper() == "Y":
        q["qrz_status"] = "sent"
    if extra.get("qrzcom_qso_upload_date"):
        q["qrz_upload_date"] = _date_in(extra["qrzcom_qso_upload_date"])
    for k in ("app_qrzlog_status", "qrzcom_qso_upload_status", "qrzcom_qso_upload_date"):
        extra.pop(k, None)
    q["mode"] = q.get("mode") or None
    return q, extra


def _field(name: str, value) -> str:
    v = str(value)
    return f"<{name.upper()}:{len(v)}>{v} "


def _out(k: str, v):
    if k in DATE_FIELDS:
        return v.replace("-", "")
    if k in TIME_FIELDS:
        return v.replace(":", "")
    if k in ("freq", "freq_rx"):
        return f"{v:.6f}".rstrip("0").rstrip(".")
    return v


def write(qsos: list[dict], *, for_qrz: bool = False, stamp: bool = True) -> str:
    """QSO rows -> ADIF text. for_qrz leaves out private notes and local QRZ bookkeeping.
    stamp=False leaves out the creation time, so the same QSOs always give the same text (git backup)."""
    head = _field("adif_ver", "3.1.4") + _field("programid", "LY7LS-Logbook")
    if stamp:
        head += _field("created_timestamp", datetime.now(timezone.utc).strftime("%Y%m%d %H%M%S"))
    lines = [f"Logbook export, {len(qsos)} QSOs\n", head, "<EOH>\n"]
    for q in qsos:
        parts = []
        for k in ADIF_COLUMNS:
            v = q.get(k)
            if v is None or v == "" or (for_qrz and k == "notes"):
                continue
            parts.append(_field(k, _out(k, v)))
        if not for_qrz:
            if q.get("qrz_status") in ("sent", "confirmed"):
                parts.append(_field("qrzcom_qso_upload_status", "Y"))
                if q.get("qrz_upload_date"):
                    parts.append(_field("qrzcom_qso_upload_date", q["qrz_upload_date"].replace("-", "")))
            if q.get("qrz_status") == "confirmed":
                parts.append(_field("app_qrzlog_status", "C"))
        for k, v in json.loads(q.get("extra") or "{}").items():
            parts.append(_field(k, v))
        lines.append("".join(parts) + "<EOR>\n")
    return "".join(lines)
