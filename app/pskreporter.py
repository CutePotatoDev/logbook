"""Who heard me: reception reports for the logbook callsign from PSKReporter (https://pskreporter.info).

One query covers the last 24 hours. PSKReporter asks clients to query at most once every 5 minutes,
so the answer is kept that long, and a query is only made while someone has the map layer open.
Only the callsign is sent.
"""
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from .bands import band_for_freq

API = "https://retrieve.pskreporter.info/query"
MAX_AGE = 300                        # seconds: PSKReporter's limit
UA = {"User-Agent": "offline-logbook/1.0 (who heard me)"}

_lock = threading.Lock()
_cache: dict[str, dict] = {}         # callsign -> {at, reports, fetched, error}


def _fetch(call: str) -> bytes:
    q = urllib.parse.urlencode({"senderCallsign": call, "flowStartSeconds": -86400, "rronly": 1, "noactive": 1})
    with urllib.request.urlopen(urllib.request.Request(f"{API}?{q}", headers=UA), timeout=60) as r:
        return r.read()


def parse(xml: bytes) -> list[dict]:
    """Reception reports, newest first, one per receiver and band."""
    out, seen = [], set()
    rows = ET.fromstring(xml).iter("receptionReport")
    for r in sorted(rows, key=lambda r: -int(r.get("flowStartSeconds") or 0)):
        hz = int(r.get("frequency") or 0)
        band = band_for_freq(hz / 1e6) if hz else None
        call = (r.get("receiverCallsign") or "").upper()
        if not call or (call, band) in seen:
            continue
        seen.add((call, band))
        snr = r.get("sNR")
        out.append({"call": call, "grid": r.get("receiverLocator") or "", "band": band,
                    "freq": round(hz / 1e6, 4) if hz else None, "mode": r.get("mode") or "",
                    "snr": int(snr) if snr and snr.lstrip("-").isdigit() else None,
                    "time": int(r.get("flowStartSeconds") or 0), "country": r.get("receiverDXCC") or ""})
    return out


def heard(call: str) -> dict:
    """{reports, fetched, error}; on a network error the last reports are kept and the error is told."""
    call = call.upper()
    with _lock:
        c = _cache.setdefault(call, {"at": 0.0, "reports": [], "fetched": None, "error": None})
        if time.time() - c["at"] >= MAX_AGE:
            try:
                c.update(reports=parse(_fetch(call)), error=None)
            except (OSError, ET.ParseError, ValueError) as err:
                c["error"] = f"PSKReporter not reachable ({type(err).__name__})"
            c["at"] = time.time()
            c["fetched"] = datetime.now(timezone.utc).strftime("%H:%M")
        return {k: c[k] for k in ("reports", "fetched", "error")}
