"""Build static/flags/dxcc.json: DXCC entity name (as in app/data/cty.csv) -> flag-icons code.

    python3 scripts/make_flags.py FLAG_ICONS_DIR

FLAG_ICONS_DIR holds country.json and flags/4x3/*.svg from the flag-icons package
(https://github.com/lipis/flag-icons, MIT licence). Only the flags that are used are copied.
Entities without their own flag get the flag of the country that governs them.
"""
import csv
import json
import shutil
import sys
from pathlib import Path

MANUAL = {
    "Agalega & St. Brandon": "mu", "Alaska": "us", "Amsterdam & St. Paul Is.": "tf", "Andaman & Nicobar Is.": "in",
    "Annobon Island": "gq", "Antigua & Barbuda": "ag", "Asiatic Russia": "ru", "Asiatic Turkey": "tr",
    "Austral Islands": "pf", "Aves Island": "ve", "Baker & Howland Islands": "um", "Balearic Islands": "es",
    "Banaba Island": "ki", "Bosnia-Herzegovina": "ba", "Bouvet": "bv", "British Virgin Islands": "vg",
    "Central Kiribati": "ki", "Ceuta & Melilla": "es", "Chagos Islands": "io", "Chatham Islands": "nz",
    "Chesterfield Islands": "nc", "Cocos Island": "cr", "Conway Reef": "fj", "Corsica": "fr", "Cote d'Ivoire": "ci",
    "Crete": "gr", "Crozet Island": "tf", "Curacao": "cw", "Czech Republic": "cz", "DPR of Korea": "kp",
    "Dem. Rep. of the Congo": "cd", "Desecheo Island": "pr", "Dodecanese": "gr", "Ducie Island": "pn",
    "East Malaysia": "my", "Easter Island": "cl", "Eastern Kiribati": "ki", "European Russia": "ru",
    "Fed. Rep. of Germany": "de", "Fernando de Noronha": "br", "Franz Josef Land": "ru", "Galapagos Islands": "ec",
    "Glorioso Islands": "tf", "Guantanamo Bay": "us", "Hawaii": "us", "Heard Island": "hm", "ITU HQ": "ch",
    "Jan Mayen": "sj", "Johnston Island": "um", "Juan Fernandez Islands": "cl", "Juan de Nova & Europa": "tf",
    "Kaliningrad": "ru", "Kerguelen Islands": "tf", "Kermadec Islands": "nz", "Kingdom of Eswatini": "sz",
    "Kure Island": "us", "Lakshadweep Islands": "in", "Lord Howe Island": "au", "Macao": "mo",
    "Macquarie Island": "au", "Madeira Islands": "pt", "Malpelo Island": "co", "Mariana Islands": "mp",
    "Market Reef": "ax", "Marquesas Islands": "pf", "Mellish Reef": "au", "Micronesia": "fm", "Midway Island": "um",
    "Minami Torishima": "jp", "Mount Athos": "gr", "N.Z. Subantarctic Is.": "nz", "Navassa Island": "um",
    "North Cook Islands": "ck", "Ogasawara": "jp", "Palestine": "ps", "Palmyra & Jarvis Islands": "um",
    "Peter 1 Island": "no", "Pitcairn Island": "pn", "Pr. Edward & Marion Is.": "za", "Pratas Island": "tw",
    "Republic of Korea": "kr", "Republic of Kosovo": "xk", "Republic of South Sudan": "ss", "Reunion Island": "re",
    "Revillagigedo": "mx", "Rodriguez Island": "mu", "Rotuma Island": "fj", "Saba & St. Eustatius": "bq",
    "Sable Island": "ca", "San Andres & Providencia": "co", "San Felix & San Ambrosio": "cl",
    "Sao Tome & Principe": "st", "Sardinia": "it", "Scarborough Reef": "cn", "Slovak Republic": "sk",
    "South Cook Islands": "ck", "South Georgia Island": "gs", "South Orkney Islands": "aq",
    "South Sandwich Islands": "gs", "South Shetland Islands": "aq", "Sov Mil Order of Malta": "mt",
    "Spratly Islands": "aq", "St. Barthelemy": "bl", "St. Helena": "sh-hl", "St. Kitts & Nevis": "kn",
    "St. Lucia": "lc", "St. Martin": "mf", "St. Paul Island": "ca", "St. Peter & St. Paul": "br",
    "St. Pierre & Miquelon": "pm", "St. Vincent": "vc", "Svalbard": "sj", "Swains Island": "as",
    "Temotu Province": "sb", "The Gambia": "gm", "Timor - Leste": "tl", "Tokelau Islands": "tk",
    "Trindade & Martim Vaz": "br", "Trinidad & Tobago": "tt", "Tristan da Cunha & Gough Islands": "sh-ta",
    "Tromelin Island": "tf", "Turks & Caicos Islands": "tc", "UK Base Areas on Cyprus": "gb",
    "US Virgin Islands": "vi", "United Nations HQ": "un", "United States": "us", "Vatican City": "va",
    "Wake Island": "um", "Wallis & Futuna Islands": "wf", "West Malaysia": "my", "Western Kiribati": "ki",
    "Willis Island": "au",
}
# Spratly Islands are disputed: no single flag fits; use none.
MANUAL["Spratly Islands"] = None

src = Path(sys.argv[1])
root = Path(__file__).resolve().parent.parent
known = {c["code"]: c for c in json.loads((src / "country.json").read_text())}
by_name = {c["name"].lower(): c["code"] for c in known.values()}

names = sorted({r[1] for r in csv.reader(open(root / "app/data/cty.csv", encoding="utf-8")) if r and not r[0].startswith("*")})
out, missing = {}, []
for n in names:
    code = MANUAL[n] if n in MANUAL else by_name.get(n.lower())
    if code is None:
        if n not in MANUAL:
            missing.append(n)
        continue
    assert code in known, (n, code)
    out[n] = code

# Also accept plain country names (as typed or imported from other logs) and common short forms.
ALIASES = {"Russia": "ru", "USA": "us", "U.S.A.": "us", "UK": "gb", "Great Britain": "gb", "South Korea": "kr",
           "North Korea": "kp", "Korea": "kr", "Czechia": "cz", "Slovakia": "sk", "Ivory Coast": "ci",
           "Vatican": "va", "Kosovo": "xk", "Eswatini": "sz", "Bosnia and Herzegovina": "ba", "Holland": "nl"}
for c in known.values():
    if c.get("iso"):
        out.setdefault(c["name"], c["code"])
for n, code in ALIASES.items():
    assert code in known, (n, code)
    out.setdefault(n, code)

dest = root / "static" / "flags"
dest.mkdir(exist_ok=True)
for old in dest.glob("*.svg"):
    old.unlink()
for code in sorted(set(out.values())):
    shutil.copy(src / "flags" / "4x3" / f"{code}.svg", dest / f"{code}.svg")
(dest / "dxcc.json").write_text(json.dumps(out, ensure_ascii=False, indent=0, sort_keys=True))
size = sum(f.stat().st_size for f in dest.glob("*.svg"))
with_flag = sum(n in out for n in names)
print(f"{with_flag} of {len(names)} DXCC entities have a flag ({len(out)} names incl. plain country names); "
      f"{len(set(out.values()))} flags, {size / 1e6:.2f} MB; unmapped: {missing}")
