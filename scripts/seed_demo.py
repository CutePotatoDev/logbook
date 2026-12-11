"""Fill a running logbook with fake QSOs in a separate "Demo (fake data)" logbook.

    .venv/bin/python scripts/seed_demo.py [http://127.0.0.1:8473] [count]

Callsigns and names are randomly generated. Delete the demo logbook to remove it all.
"""
import json
import random
import string
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8473"
COUNT = int(sys.argv[2]) if len(sys.argv) > 2 else 400
rnd = random.Random(73)

# prefix, country, continent, cq, itu, grid squares of the cities, cities, first names, weight
COUNTRIES = [
    ('DL', 'Germany', 'EU', 14, 28, ['JO62', 'JO53', 'JN58', 'JO30', 'JO61'], ['Berlin', 'Hamburg', 'München', 'Köln', 'Leipzig'], ['Hans', 'Jürgen', 'Klaus', 'Stefan', 'Uwe'], 14),
    ('SP', 'Poland', 'EU', 15, 28, ['KO02', 'JO90', 'JO94', 'JO82'], ['Warszawa', 'Kraków', 'Gdańsk', 'Poznań'], ['Jan', 'Piotr', 'Marek', 'Tomasz'], 10),
    ('OH', 'Finland', 'EU', 15, 18, ['KP20', 'KP20', 'KP11', 'KP25'], ['Helsinki', 'Espoo', 'Tampere', 'Oulu'], ['Martti', 'Jari', 'Pekka', 'Timo'], 6),
    ('ES', 'Estonia', 'EU', 15, 29, ['KO29', 'KO38', 'KO18'], ['Tallinn', 'Tartu', 'Pärnu'], ['Raul', 'Tõnu', 'Andres'], 5),
    ('YL', 'Latvia', 'EU', 15, 29, ['KO26', 'KO06', 'KO35'], ['Riga', 'Liepāja', 'Daugavpils'], ['Andris', 'Juris', 'Aivars'], 6),
    ('LY', 'Lithuania', 'EU', 15, 29, ['KO24', 'KO14', 'KO05', 'KO15'], ['Vilnius', 'Kaunas', 'Klaipėda', 'Šiauliai'], ['Jonas', 'Darius', 'Rimas', 'Tomas'], 9),
    ('G', 'England', 'EU', 14, 27, ['IO91', 'IO91', 'IO81', 'IO93'], ['London', 'Reading', 'Bristol', 'Leeds'], ['Don', 'Paul', 'Steve', 'John'], 8),
    ('F', 'France', 'EU', 14, 27, ['JN18', 'JN25', 'JN03', 'IN97'], ['Paris', 'Lyon', 'Toulouse', 'Nantes'], ['Pierre', 'Jean', 'Michel'], 6),
    ('I', 'Italy', 'EU', 15, 28, ['JN61', 'JN45', 'JN35', 'JN70'], ['Roma', 'Milano', 'Torino', 'Napoli'], ['Marco', 'Giuseppe', 'Luca'], 7),
    ('EA', 'Spain', 'EU', 14, 37, ['IN80', 'IM99', 'IM67'], ['Madrid', 'Valencia', 'Sevilla'], ['José', 'Antonio', 'Carlos'], 6),
    ('OK', 'Czech Republic', 'EU', 15, 28, ['JO70', 'JN89', 'JO79'], ['Praha', 'Brno', 'Ostrava'], ['Petr', 'Pavel', 'Jiří'], 6),
    ('HA', 'Hungary', 'EU', 15, 28, ['JN97', 'KN07', 'KN06'], ['Budapest', 'Debrecen', 'Szeged'], ['Antal', 'Gábor', 'László'], 4),
    ('UR', 'Ukraine', 'EU', 16, 29, ['KO50', 'KN29', 'KN46'], ['Kyiv', 'Lviv', 'Odesa'], ['Oleh', 'Andriy', 'Taras'], 5),
    ('SM', 'Sweden', 'EU', 14, 18, ['JO99', 'JO57', 'JO65'], ['Stockholm', 'Göteborg', 'Malmö'], ['Lars', 'Anders', 'Erik'], 5),
    ('W', 'United States', 'NA', 5, 8, ['FN42', 'EM12', 'DM79', 'CN87', 'EM73'], ['Boston', 'Dallas', 'Denver', 'Seattle', 'Atlanta'], ['Bob', 'Mike', 'Dave', 'Jim'], 9),
    ('VE', 'Canada', 'NA', 5, 9, ['FN03', 'FN35', 'FN25'], ['Toronto', 'Montréal', 'Ottawa'], ['Ken', 'Gary', 'Luc'], 3),
    ('JA', 'Japan', 'AS', 25, 45, ['PM95', 'PM74', 'PM85'], ['Tokyo', 'Osaka', 'Nagoya'], ['Tak', 'Hiro', 'Ken'], 4),
    ('VK', 'Australia', 'OC', 30, 59, ['QF56', 'QF22', 'OF78'], ['Sydney', 'Melbourne', 'Perth'], ['Tim', 'Bruce', 'Greg'], 2),
    ('PY', 'Brazil', 'SA', 11, 15, ['GG66', 'GG87', 'GG54'], ['São Paulo', 'Rio de Janeiro', 'Curitiba'], ['João', 'Paulo', 'Marcos'], 3),
    ('ZS', 'South Africa', 'AF', 38, 57, ['KG44', 'JF96', 'KF59'], ['Pretoria', 'Cape Town', 'Durban'], ['Chris', 'Johan', 'Pieter'], 2),
    ('EA8', 'Canary Islands', 'AF', 33, 36, ['IL28', 'IL38'], ['Las Palmas', 'Santa Cruz'], ['Manuel', 'Juan'], 2),
    ('4X', 'Israel', 'AS', 20, 39, ['KM72', 'KM72'], ['Tel Aviv', 'Haifa'], ['Avi', 'Moshe'], 1),
    ('LU', 'Argentina', 'SA', 13, 14, ['GF05', 'FF78'], ['Buenos Aires', 'Córdoba'], ['Diego', 'Ricardo'], 2),
]
# freq MHz, mode, weight
SLOTS = [
    (14.074, "FT8", 22), (7.074, "FT8", 12), (3.573, "FT8", 6), (21.074, "FT8", 7), (28.074, "FT8", 5),
    (10.136, "FT8", 6), (18.100, "FT8", 4), (24.915, "FT8", 2), (50.313, "FT8", 3), (14.080, "FT4", 3),
    (14.025, "CW", 5), (7.012, "CW", 6), (3.530, "CW", 3), (10.115, "CW", 3), (21.030, "CW", 2),
    (14.250, "SSB", 6), (7.150, "SSB", 6), (3.750, "SSB", 3), (21.300, "SSB", 2), (28.450, "SSB", 2),
    (145.500, "FM", 2), (14.083, "RTTY", 1),
]
NOTES = ["", "", "", "", "", "Tnx QSO", "Nice signal", "Weak, QSB", "POTA activation", "Contest QSO",
            "First QSO with this country", "Portable station", "73!", "Pile-up"]


def api(method, path, body=None):
    req = urllib.request.Request(URL + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.load(r) if r.status != 204 else None


def callsign(prefix):
    p = prefix if len(prefix) > 1 and not prefix[-1].isdigit() else prefix
    digit = "" if prefix[-1].isdigit() else str(rnd.randint(0, 9))
    suffix = "".join(rnd.choices(string.ascii_uppercase, k=rnd.choice([2, 3, 3])))
    return f"{p}{digit}{suffix}"


def rst(mode):
    if mode in ("FT8", "FT4"):
        return f"{rnd.randint(-22, 8):+03d}"
    if mode in ("SSB", "FM"):
        return rnd.choice(["59", "59", "57", "55", "58"])
    return rnd.choice(["599", "599", "579", "559", "589"])


def main():
    existing = [l for l in api("GET", "/api/logbooks") if l["name"] == "Demo (fake data)"]
    if existing:
        sys.exit(f"Demo logbook already exists (id {existing[0]['id']}); delete it first to reseed.")
    lb = api("POST", "/api/logbooks", {
        "name": "Demo (fake data)", "callsign": "LY7LS", "my_gridsquare": "KO24pq", "my_city": "Vilnius",
        "my_country": "Lithuania", "my_cq_zone": "15", "my_itu_zone": "29", "tx_pwr": "100",
        "my_rig": "IC-7300", "my_antenna": "EFHW 80-10m"})
    # a pool of regulars worked repeatedly, plus one-off stations
    pool = []
    for _ in range(140):
        c = rnd.choices(COUNTRIES, weights=[x[-1] for x in COUNTRIES])[0]
        i = rnd.randrange(len(c[6]))                      # city and its grid square
        pool.append({"call": callsign(c[0]), "country": c[1], "cont": c[2], "cq_zone": str(c[3]),
                     "itu_zone": str(c[4]), "name": rnd.choice(c[7]), "qth": c[6][i],
                     "gridsquare": c[5][i] + "".join(rnd.choices("abcdefghijklmnopqrstuvwx", k=2))})
    # operating sessions: some evenings with bursts of QSOs
    day, made, skipped = date(2025, 1, 4), 0, 0
    end = date(2026, 12, 9)
    while made < COUNT and day <= end:
        if rnd.random() < .155:
            hour, minute = rnd.choice([6, 7, 17, 18, 19, 20, 21]), rnd.randint(0, 59)
            for _ in range(rnd.choice([1, 1, 2, 3, 4, 6, 9])):
                f, mode, _w = rnd.choices(SLOTS, weights=[s[2] for s in SLOTS])[0]
                st = rnd.choice(pool[:30]) if rnd.random() < .3 else rnd.choice(pool)
                minute += rnd.randint(1, 6)
                hour, minute = (hour + minute // 60) % 24, minute % 60
                age = (end - day).days
                qrz = rnd.choices(["confirmed", "sent", None], weights=[45, 35, 20] if age > 60 else [10, 30, 60])[0]
                q = {**st, "qso_date": day.isoformat(), "time_on": f"{hour:02d}:{minute:02d}",
                     "freq": round(f + rnd.randint(-3, 3) * (0.001 if mode in ("FT8", "FT4", "RTTY") else 0.003), 3),
                     "mode": mode, "rst_sent": rst(mode), "rst_rcvd": rst(mode),
                     "notes": rnd.choice(NOTES) or None, "qrz_status": qrz,
                     "qrz_upload_date": (day + timedelta(days=rnd.randint(0, 5))).isoformat() if qrz else None,
                     "lotw_qsl_rcvd": "Y" if rnd.random() < .3 else None}
                if mode == "SSB":
                    q["submode"] = "USB" if f > 10 else "LSB"
                if rnd.random() < .15:
                    q["name"] = None
                try:
                    api("POST", f"/api/logbooks/{lb['id']}/qsos", q)
                    made += 1
                except urllib.error.HTTPError as e:
                    skipped += 1
                    if e.code != 409:
                        print("skip", q["call"], e.read().decode()[:120])
        day += timedelta(days=1)
    print(f"Logbook {lb['id']} 'Demo (fake data)': {made} QSOs added, {skipped} skipped")


if __name__ == "__main__":
    main()
