"""DX cluster spots from DXSummit (https://www.dxsummit.fi), read through its public JSON API.

The newest 200 spots are fetched at most once a minute, and only when someone looks at the Spots tab
(no polling in the background). No login and no callsign are sent. Each spot gets its band, a mode
(from the spot text, else guessed from the frequency), and the country from the logbook's own prefix list.
"""
import json
import re
import threading
import time
import urllib.request
from datetime import datetime, timezone

from .bands import MODES, band_for_freq

API = "https://www.dxsummit.fi/api/v1/spots?limit=200"
SOURCE = "DXSummit"
MAX_AGE = 60                      # seconds between fetches
UA = {"User-Agent": "offline-logbook/1.0 (dx spots)"}

FT8 = [1840, 3573, 5357, 7074, 10136, 14074, 18100, 21074, 24915, 28074, 50313, 144174]
FT4 = [3575.5, 7047.5, 10140, 14080, 18104, 21140, 24919, 28180, 50318]
CW_TOP = {"160m": 1840, "80m": 3570, "60m": 5354, "40m": 7040, "30m": 10150, "20m": 14070, "17m": 18095,
          "15m": 21070, "12m": 24915, "10m": 28070, "6m": 50100, "2m": 144150}   # below: CW, above: SSB
WORDS = {"USB": "SSB", "LSB": "SSB", "PSK31": "PSK", "PSK63": "PSK"}
CALL_RE = re.compile(r"^(?=.*\d)(?=.*[A-Z])[A-Z0-9/]{3,}$")      # drops junk spots such as "5"
MODE_RE = re.compile(r"\b(" + "|".join(sorted({*MODES, *WORDS}, key=len, reverse=True)) + r")\b")

_lock = threading.Lock()
_cache = {"at": 0.0, "spots": [], "error": None}


def mode_for(khz: float, band: str | None, info: str) -> tuple[str | None, bool]:
    """(mode, guessed): from the spot text, else from where it is in the band."""
    m = MODE_RE.search((info or "").upper())
    if m:
        return WORDS.get(m[1], m[1]), False
    if any(abs(khz - f) <= 3 for f in FT8):
        return "FT8", True
    if any(abs(khz - f) <= 3 for f in FT4):
        return "FT4", True
    if band in CW_TOP:
        return ("CW" if khz < CW_TOP[band] or band == "30m" else "SSB"), True
    return None, True


def _fetch() -> list:
    with urllib.request.urlopen(urllib.request.Request(API, headers=UA), timeout=15) as r:
        return json.load(r)


def latest() -> dict:
    """{spots, fetched, error}; on a network error the last spots are kept and the error is told."""
    with _lock:
        if time.time() - _cache["at"] < MAX_AGE:
            return dict(_cache)
        try:
            raw = _fetch()
            spots, seen = [], set()
            for s in raw:                                      # newest first: keep one spot per call and band
                khz = float(s.get("frequency") or 0)
                band = band_for_freq(khz / 1000)
                call = (s.get("dx_call") or "").upper()
                if not CALL_RE.match(call) or (call, band) in seen:
                    continue
                seen.add((call, band))
                mode, guessed = mode_for(khz, band, s.get("info") or "")
                spots.append({"id": s.get("id"), "time": s.get("time"), "call": call,
                              "freq": round(khz / 1000, 5), "band": band, "mode": mode, "mode_guess": guessed,
                              "info": s.get("info") or "", "spotter": s.get("de_call") or "",
                              "dx_country": s.get("dx_country") or ""})
            _cache.update(spots=spots, error=None)
        except (OSError, ValueError) as err:
            _cache["error"] = f"{SOURCE} not reachable ({type(err).__name__})"
        _cache["at"] = time.time()
        _cache["fetched"] = datetime.now(timezone.utc).strftime("%H:%M:%S")
        return dict(_cache)
