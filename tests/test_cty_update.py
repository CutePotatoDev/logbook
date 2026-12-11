"""Updating the country list from the page (no network)."""
from app import cty

GOOD = cty.BUNDLED.read_text(encoding="ascii")


def test_update_country_list(client, lb, monkeypatch):
    assert client.get("/api/countries").json()["countries"] > 300
    # a newer list: one more exact callsign
    newer = GOOD.replace("1A,Sov Mil Order of Malta,246,EU,15,28,41.90,-12.43,-1.0,1A;",
                         "1A,Sov Mil Order of Malta,246,EU,15,28,41.90,-12.43,-1.0,1A =LY9TEST;")
    calls = []
    monkeypatch.setattr(cty, "_download", lambda since: calls.append(since) or (200, newer.encode(), "Mon, 30 Nov 2026 23:48:24 GMT"))
    r = client.post("/api/countries/update").json()
    assert r["changed"] and r["updated"] and r["date"] == "2026-11-30"
    assert cty.lookup("LY9TEST")["country"] == "Sov Mil Order of Malta"          # used at once
    # nothing new: If-Modified-Since sent, 304 keeps the list
    monkeypatch.setattr(cty, "_download", lambda since: calls.append(since) or (304, b"", since))
    r = client.post("/api/countries/update").json()
    assert not r["changed"] and calls[-1] == "Mon, 30 Nov 2026 23:48:24 GMT" and r["checked"]
    # a broken download is refused, the list in use stays
    monkeypatch.setattr(cty, "_download", lambda since: (200, b"<html>oops</html>", None))
    r = client.post("/api/countries/update")
    assert r.status_code == 502 and "old" in r.json()["detail"]
    assert cty.lookup("LY9TEST")
    monkeypatch.setattr(cty, "_download", lambda since: (_ for _ in ()).throw(OSError("down")))
    assert "not reachable" in client.post("/api/countries/update").json()["detail"]
