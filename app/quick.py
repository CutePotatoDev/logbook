"""One-line QSO entry: "ly2ab 14.074 ft8 -10 -12 jonas @kaunas" -> QSO fields.

The first word is the callsign. The other words may come in any order:
  14.074 / 14,074 / 14074       frequency (MHz with a decimal point, or kHz as a whole number)
  20m, 70cm, 80, 40, 2, 70      band (a bare number is a band: 17, 15, 12 are never reports)
  cw, ssb, ft8, usb, lsb, …     mode
  599, 59, -10, +05             reports: the first is sent, the second received
  KO24pq                        grid square
  @kaunas …                     QTH: everything after @
  any other words               name
"""
import re

from .bands import BAND_NAMES, MODES

CALL_RE = re.compile(r"^(?=.*\d)(?=.*[A-Z])[A-Z0-9]+(/[A-Z0-9]+)*$")
FREQ_RE = re.compile(r"^\d+[.,]\d+$")
KHZ_RE = re.compile(r"^\d{4,6}$")
RST_RE = re.compile(r"^([1-5][1-9][1-9]?|[+-]\d{1,2})$")
GRID_RE = re.compile(r"^[A-Ra-r]{2}\d{2}([A-Xa-x]{2})?$")
MODE_ALIAS = {"USB": "SSB", "LSB": "SSB"}


def parse(text: str) -> dict:
    """Fields found in the line; ValueError with a message for the user."""
    words = text.split()
    if not words:
        raise ValueError("Type a callsign")
    call = words[0].upper()
    if not CALL_RE.match(call):
        raise ValueError(f"Start the line with the callsign (“{words[0]}” is not one)")
    out: dict = {"call": call}
    reports, name, qth = [], [], []
    for i, w in enumerate(words[1:], 1):
        u = w.upper()
        if w.startswith("@"):                                   # QTH: the rest of the line
            qth = [w[1:], *words[i + 1:]]
            break
        if FREQ_RE.match(w):
            mhz = float(w.replace(",", "."))
            out["freq"] = mhz / 1000 if mhz >= 1000 else mhz      # 14074.5 is kHz
        elif KHZ_RE.match(w) and 1800 <= int(w) <= 450000:
            out["freq"] = int(w) / 1000
        elif w.lower() in BAND_NAMES:
            out["band"] = w.lower()
        elif w.isdigit() and (f"{w}m" in BAND_NAMES or w == "70"):           # 80 -> 80m, 70 -> 70cm
            out["band"] = "70cm" if w == "70" else f"{w}m"
        elif u in MODES or u in MODE_ALIAS:
            out["mode"] = MODE_ALIAS.get(u, u)
        elif RST_RE.match(w):
            reports.append(w)
        elif GRID_RE.match(w):
            out["gridsquare"] = w[:4].upper() + w[4:].lower()
        else:
            name.append(w)
    if len(reports) > 2:
        raise ValueError("More than two reports: give sent, then received")
    for field, rep in zip(("rst_sent", "rst_rcvd"), reports):
        out[field] = rep
    cap = lambda ws: " ".join(w.capitalize() if w.islower() else w for w in ws if w)   # jonas -> Jonas
    if name:
        out["name"] = cap(name)
    if cap(qth):
        out["qth"] = cap(qth)
    return out
