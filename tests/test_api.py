import json
import pytest

def qso(**kw):
    base = {"call": "dl1abc", "qso_date": "2026-12-01", "time_on": "12:34", "freq": 14.074, "mode": "ft8"}
    base.update(kw)
    return base


def test_logbook_normalises(lb):
    assert lb["callsign"] == "LY7LS"
    assert lb["my_gridsquare"] == "KO24pq"


def test_create_qso_derives_band_rst_station(client, lb):
    r = client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso())
    assert r.status_code == 201, r.text
    q = r.json()
    assert (q["call"], q["band"], q["mode"], q["time_on"]) == ("DL1ABC", "20m", "FT8", "12:34:00")
    assert q["rst_sent"] == "-10"
    assert q["station_callsign"] == "LY7LS" and q["my_gridsquare"] == "KO24pq"


def test_dupe_rejected_then_allowed(client, lb):
    url = f"/api/logbooks/{lb['id']}/qsos"
    assert client.post(url, json=qso()).status_code == 201
    assert client.post(url, json=qso(time_on="12:34:30")).status_code == 409
    assert client.post(url + "?allow_dupe=true", json=qso()).status_code == 201


def test_validation(client, lb):
    url = f"/api/logbooks/{lb['id']}/qsos"
    assert client.post(url, json=qso(call="DL 1ABC")).status_code == 422
    assert client.post(url, json=qso(freq=13.0)).status_code == 422          # out of band
    assert client.post(url, json=qso(freq=13.0, band="20m")).status_code == 422
    assert client.post(url, json=qso(band="40m")).status_code == 422          # freq/band mismatch


def test_list_filter_sort_page(client, lb):
    url = f"/api/logbooks/{lb['id']}/qsos"
    for i, (c, f) in enumerate([("SP1A", 7.074), ("OH2B", 14.074), ("G3C", 14.2)]):
        client.post(url, json=qso(call=c, freq=f, time_on=f"10:0{i}", mode="SSB" if f == 14.2 else "FT8"))
    r = client.get(url, params={"band": "20m"}).json()
    assert r["total"] == 2 and r["items"][0]["call"] == "G3C"   # newest first
    r = client.get(url, params={"q": "oh2", "sort": "call", "dir": "asc"}).json()
    assert [x["call"] for x in r["items"]] == ["OH2B"]
    r = client.get(url, params={"per_page": 2, "page": 2}).json()
    assert r["total"] == 3 and len(r["items"]) == 1


def test_update_and_delete(client, lb):
    q = client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso()).json()
    r = client.put(f"/api/qsos/{q['id']}", json=qso(name="Hans", freq=7.074))
    assert r.json()["name"] == "Hans" and r.json()["band"] == "40m"
    assert client.post("/api/qsos/delete", json={"ids": [q["id"]]}).json() == {"deleted": 1}
    assert client.get(f"/api/qsos/{q['id']}").status_code == 404


def test_summary_and_qrz_filter(client, lb):
    url = f"/api/logbooks/{lb['id']}/qsos"
    client.post(url, json=qso(qrz_status="confirmed", country="Germany"))
    client.post(url, json=qso(call="SP1A", freq=7.074, qso_date="2025-05-01"))
    s = client.get(f"/api/logbooks/{lb['id']}/summary").json()
    assert s["total"] == 2 and s["calls"] == 2 and s["countries"] == 2   # SP1A gets Poland from the call
    assert [b["band"] for b in s["bands"]] == ["40m", "20m"]
    assert s["years"] == [{"year": "2026", "count": 1}, {"year": "2025", "count": 1}]
    assert s["qrz"] == {"confirmed": 1, "none": 1}
    assert len(s["recent"]) == 2 and s["recent"][0]["call"] == "DL1ABC"
    assert client.get(url, params={"qrz": "none"}).json()["items"][0]["call"] == "SP1A"


def test_update_keeps_fields_not_sent(client, lb):
    q = client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso(tx_pwr="5", my_rig="KX2")).json()
    r = client.put(f"/api/qsos/{q['id']}", json=qso(name="Hans")).json()
    assert (r["name"], r["tx_pwr"], r["my_rig"]) == ("Hans", "5", "KX2")


def test_import_dry_run_then_import(client, lb):
    from tests.test_adif import SAMPLE
    url = f"/api/logbooks/{lb['id']}/import/adif"
    r = client.post(url, content=SAMPLE.encode()).json()
    assert (r["records"], r["new"], r["duplicates"], r["error_count"], r["imported"]) == (4, 2, 0, 2, 0)
    assert {e["call"] for e in r["errors"]} == {"BAD!", "OH2B"}       # bad call; no band or freq
    assert client.get(f"/api/logbooks/{lb['id']}/qsos").json()["total"] == 0
    r = client.post(url + "?dry_run=false", content=SAMPLE.encode()).json()
    assert r["imported"] == 2 and r["backup"].endswith("-before-import.db")
    items = client.get(f"/api/logbooks/{lb['id']}/qsos").json()["items"]
    dl = next(i for i in items if i["call"] == "DL1ABC")
    assert dl["band"] == "20m" and dl["qrz_status"] == "confirmed" and json.loads(dl["extra"])["sig"] == "POTA"
    assert dl["station_callsign"] == "LY7LS"
    r = client.post(url + "?dry_run=false", content=SAMPLE.encode()).json()
    assert (r["new"], r["duplicates"]) == (0, 2)
    assert client.post(url, content=b"hello").status_code == 422


def test_export_and_qrz_flow(client, lb):
    url = f"/api/logbooks/{lb['id']}"
    client.post(url + "/qsos", json=qso(notes="secret"))
    client.post(url + "/qsos", json=qso(call="SP1A", qrz_status="confirmed"))
    r = client.get(url + "/export.adi")
    assert r.headers["x-qso-count"] == "2" and "LY7LS-" in r.headers["content-disposition"]
    assert "secret" in r.text
    r = client.get(url + "/export.adi", params={"qrz": "none", "for_qrz": True})
    assert r.headers["x-qso-count"] == "1" and "secret" not in r.text and "-qrz-" in r.headers["content-disposition"]
    ids = [int(i) for i in r.headers["x-qso-ids"].split(",")]
    assert client.post(url + "/qrz/mark-uploaded", json={"ids": ids}).json() == {"marked": 1}
    assert client.post(url + "/qrz/mark-uploaded", json={"ids": ids}).json() == {"marked": 0}
    s = client.get(url + "/summary").json()
    assert s["qrz"] == {"confirmed": 1, "sent": 1}
    r = client.get(url + "/export.csv", params={"band": "20m"})
    lines = r.text.lstrip("﻿").splitlines()
    assert lines[0].startswith("call,qso_date,time_on") and len(lines) == 3


def test_backups_and_delete_logbook(client, lb):
    assert any(b["reason"] == "daily" for b in client.get("/api/backups").json())
    assert client.post("/api/backups").json()["reason"] == "manual"
    assert client.delete(f"/api/logbooks/{lb['id']}").status_code == 204
    assert any(b["reason"] == "before-delete" for b in client.get("/api/backups").json())


def test_country_lookup_and_callinfo(client, lb):
    url = f"/api/logbooks/{lb['id']}"
    q = client.post(url + "/qsos", json=qso(call="DL/LY2XX", name="Vytas")).json()
    assert (q["country"], q["dxcc"], q["cont"], q["cq_zone"]) == ("Fed. Rep. of Germany", "230", "EU", "14")
    q2 = client.post(url + "/qsos", json=qso(call="EA8ZZ", country="Canaries")).json()
    assert q2["country"] == "Canaries" and q2["cont"] == "AF"        # given value kept, blanks filled
    r = client.get(url + "/callinfo", params={"call": "dl/ly2xx"}).json()
    assert r["count"] == 1 and r["previous"][0]["name"] == "Vytas" and r["entity"]["country"] == "Fed. Rep. of Germany"
    assert client.get(url + "/callinfo", params={"call": "DL/LY2XX", "exclude": q["id"]}).json()["count"] == 0
    assert client.get(url + "/qsos", params={"call": "ea8zz"}).json()["total"] == 1


def test_map(client, lb):
    from app.main import grid_center
    assert grid_center("KO24") == (54.5, 25.0)
    assert grid_center("ko24pq")[0] == pytest.approx(54.6875) and grid_center("ZZ99") is None
    url = f"/api/logbooks/{lb['id']}"
    client.post(url + "/qsos", json=qso(gridsquare="JO62qm", qrz_status="confirmed"))
    client.post(url + "/qsos", json=qso(call="DL2XX", gridsquare="JO62", time_on="13:00"))
    client.post(url + "/qsos", json=qso(call="JA1ZZ", time_on="14:00"))           # no grid -> Japan
    m = client.get(url + "/map").json()
    assert "home" not in m and m["qsos"] == 3 and m["placed"] == 3
    jo = next(s for s in m["spots"] if s["label"] == "JO62")
    assert (jo["count"], jo["grid"]) == (2, True) and "confirmed" not in jo and set(jo["calls"]) == {"DL1ABC", "DL2XX"} and jo["stations"] == 2
    assert any(s["label"] == "Japan" and not s["grid"] for s in m["spots"])
    assert client.get(url + "/map", params={"band": "40m"}).json()["qsos"] == 0


def test_osm_tile_cache(client):                                   # tiles live next to the test database
    assert client.get("/api/map-cache").json() == {"tiles": 0, "bytes": 0}
    assert client.get("/osm/10/580/330.png").status_code == 204           # OSM: nothing saved yet
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 50
    assert client.put("/osm/10/580/330.png", content=png).status_code == 204
    r = client.get("/osm/10/580/330.png")
    assert r.status_code == 200 and r.content == png
    import time as _t
    assert int(r.headers["X-Tile-Expires"]) / 1000 > _t.time() + 6.9 * 86400   # kept at least 7 days
    assert client.put("/osm/10/580/330.png", content=b"<html>").status_code == 422
    assert client.put("/osm/30/0/0.png", content=png).status_code == 422
    client.put("/osm/10/580/330.png", content=b"")                          # rejected, old copy stays
    assert client.get("/api/map-cache").json() == {"tiles": 1, "bytes": len(png)}
