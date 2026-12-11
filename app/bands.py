"""Amateur bands (ADIF band names, MHz edges) and common modes."""

BANDS: list[tuple[str, float, float]] = [
    ("2190m", 0.1357, 0.1378),
    ("630m", 0.472, 0.479),
    ("160m", 1.8, 2.0),
    ("80m", 3.5, 4.0),
    ("60m", 5.06, 5.45),
    ("40m", 7.0, 7.3),
    ("30m", 10.1, 10.15),
    ("20m", 14.0, 14.35),
    ("17m", 18.068, 18.168),
    ("15m", 21.0, 21.45),
    ("12m", 24.89, 24.99),
    ("10m", 28.0, 29.7),
    ("6m", 50.0, 54.0),
    ("4m", 70.0, 71.0),
    ("2m", 144.0, 148.0),
    ("1.25m", 222.0, 225.0),
    ("70cm", 420.0, 450.0),
    ("23cm", 1240.0, 1300.0),
    ("13cm", 2300.0, 2450.0),
]
BAND_NAMES = [b[0] for b in BANDS]

MODES = [
    "SSB", "CW", "FT8", "FT4", "RTTY", "PSK", "AM", "FM",
    "JT65", "JS8", "MFSK", "OLIVIA", "SSTV", "DIGITALVOICE", "JT9", "Q65", "MSK144",
]


def band_for_freq(mhz: float | None) -> str | None:
    if mhz is None:
        return None
    for name, lo, hi in BANDS:
        if lo <= mhz <= hi:
            return name
    return None


def default_rst(mode: str | None) -> str:
    m = (mode or "").upper()
    if m in ("SSB", "AM", "FM", "DIGITALVOICE"):
        return "59"
    if m in ("FT8", "FT4", "JT65", "JT9", "Q65", "MSK144", "JS8"):
        return "-10"
    return "599"
