"""Who heard me (PSKReporter): parsing and the map endpoint, no network."""
import time

from app import pskreporter


def xml(now):
    rep = '<receptionReport receiverCallsign="{c}" receiverLocator="{g}" senderCallsign="LY7LS" frequency="{f}" ' \
          'flowStartSeconds="{t}" mode="FT8" sNR="{s}" receiverDXCC="X" />'
    rows = [rep.format(c="OH1AA", g="KP20le", f=14075000, t=now - 60, s=-12),
            rep.format(c="OH1AA", g="KP20le", f=14075100, t=now - 600, s=-20),      # same receiver and band: older one dropped
            rep.format(c="VK2XX", g="QF56", f=14075200, t=now - 5 * 3600, s=-21),
            rep.format(c="NOGRID", g="", f=7074000, t=now - 60, s=-5)]
    return f'<?xml version="1.0"?><receptionReports>{"".join(rows)}</receptionReports>'.encode()


def test_heard_me(client, lb, monkeypatch):
    now = int(time.time())
    asked = []
    monkeypatch.setattr(pskreporter, "_fetch", lambda call: asked.append(call) or xml(now))
    pskreporter._cache.clear()
    client.put(f"/api/logbooks/{lb['id']}", json={**{k: lb[k] for k in ("name", "callsign")}, "my_gridsquare": "KO24pq"})
    url = f"/api/logbooks/{lb['id']}/heard"
    assert client.get(url).status_code == 409 and not asked                 # off until switched on in Settings
    client.put("/api/prefs", json={"heard": True})
    d = client.get(url + "?hours=1").json()
    assert [r["call"] for r in d["reports"]] == ["OH1AA"]                    # VK is 5 h old, NOGRID has no place
    r = d["reports"][0]
    assert (r["band"], r["snr"], r["mode"]) == ("20m", -12, "FT8") and 580 < r["km"] < 640       # Vilnius - Helsinki
    assert [r["call"] for r in client.get(url + "?hours=6").json()["reports"]] == ["OH1AA", "VK2XX"]
    assert len(asked) == 1                                                  # PSKReporter asked once per 5 minutes
