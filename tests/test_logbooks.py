"""One primary logbook, temporary ones for activations; switching, merging, checking the others on entry."""
from tests.test_api import qso


def lbs(client):
    return {l["name"]: l for l in client.get("/api/logbooks").json()}


def test_primary_temporary_switch_merge(client, lb):
    pota = client.post("/api/logbooks", json={"name": "POTA LY-0001", "callsign": "LY7LS/P"}).json()
    got = lbs(client)
    assert got["Main"]["primary"] and not got["POTA LY-0001"]["primary"]
    assert got["POTA LY-0001"]["active"] and not got["Main"]["active"]          # a new logbook is put in use
    assert list(got)[0] == "Main"                                                # primary listed first
    client.post(f"/api/logbooks/{lb['id']}/activate")
    assert lbs(client)["Main"]["active"]
    # QSOs: one already in Main (dupe), two new
    client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso(call="DL1ABC"))
    for q in (qso(call="DL1ABC"), qso(call="OK1XX"), qso(call="SP1Z", qso_date="2019-05-01")):
        assert client.post(f"/api/logbooks/{pota['id']}/qsos", json=q).status_code == 201
    # the primary cannot be merged away or deleted while a temporary one exists
    assert client.post(f"/api/logbooks/{lb['id']}/merge", json={"into": pota["id"]}).status_code == 409
    assert client.delete(f"/api/logbooks/{lb['id']}").status_code == 409
    r = client.post(f"/api/logbooks/{pota['id']}/merge", json={"into": lb["id"]}).json()
    assert (r["moved"], r["dupes"]) == (2, 1)
    moved = client.get(f"/api/logbooks/{lb['id']}/qsos?q=OK1XX").json()["items"][0]
    assert moved["notes"] == "POTA LY-0001" and not moved["comment"]            # merge leaves a private note
    assert lbs(client)["Main"]["qso_count"] == 3 and lbs(client)["Main"]["active"]
    assert list(lbs(client)) == ["Main"] and lbs(client)["Main"]["active"]


def test_merge_deletes_emptied_logbook(client, lb):
    t = client.post("/api/logbooks", json={"name": "Field day", "callsign": "LY7LS"}).json()
    client.post(f"/api/logbooks/{t['id']}/qsos", json=qso(call="G4ABC"))
    r = client.post(f"/api/logbooks/{t['id']}/merge", json={"into": lb["id"]}).json()
    assert r["moved"] == 1 and list(lbs(client)) == ["Main"]


def test_check_other_logbooks_on_entry(client, lb):
    client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso(call="LY2AB", name="Jonas", qth="Kaunas"))
    t = client.post("/api/logbooks", json={"name": "Contest", "callsign": "LY7LS"}).json()
    info = lambda: client.get(f"/api/logbooks/{t['id']}/callinfo?call=LY2AB").json()
    assert info()["count"] == 0 and info()["others"] == []                       # off by default
    assert client.put("/api/prefs", json={"check_others": True}).json() == {"check_others": True, "spots": False, "heard": False}
    o = info()["others"]
    assert [(x["logbook"], x["primary"], x["count"], x["previous"][0]["name"], x["previous"][0]["qth"]) for x in o] \
        == [("Main", True, 1, "Jonas", "Kaunas")]
    q = client.post(f"/api/logbooks/{t['id']}/qsos/quick", json={"text": "ly2ab 14.074 ft8"}).json()
    assert (q["name"], q["qth"]) == ("Jonas", "Kaunas")                         # one-line entry prefilled too


def test_git_backup_writes_primary_only(client, lb, tmp_path):
    from app import gitbackup
    client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso(call="DL1ABC"))
    t = client.post("/api/logbooks", json={"name": "POTA", "callsign": "LY7LS/P"}).json()   # in use now
    client.post(f"/api/logbooks/{t['id']}/qsos", json=qso(call="OK1XX"))
    repo = tmp_path / "repo"
    repo.mkdir()
    assert gitbackup._write_files(repo) == 1
    text = "".join(f.read_text() for f in (repo / "logbook").glob("qsos-*.adi"))
    assert "DL1ABC" in text and "OK1XX" not in text
    assert '"name": "Main"' in (repo / "logbook" / "logbook.json").read_text()
    assert "active_logbook" not in (repo / "logbook" / "settings.json").read_text()
