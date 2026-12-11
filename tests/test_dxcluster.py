"""DX cluster spots: parsing DXSummit data and marking spots against the log (no network)."""
from app import dxcluster
from tests.test_api import qso

RAW = [
    {"id": 3, "time": "2026-12-10T18:19:00", "dx_call": "dl1abc", "frequency": 14074.0, "info": "", "de_call": "LY2AA", "dx_country": "Germany"},
    {"id": 2, "time": "2026-12-10T18:18:00", "dx_call": "DL1ABC", "frequency": 14075.0, "info": "", "de_call": "LY3BB", "dx_country": "Germany"},
    {"id": 1, "time": "2026-12-10T18:17:00", "dx_call": "5", "frequency": 18100.0, "info": "FT8", "de_call": "K1AA", "dx_country": ""},
    {"id": 0, "time": "2026-12-10T18:16:00", "dx_call": "JA1XYZ", "frequency": 7012.0, "info": "", "de_call": "K1AA", "dx_country": "Japan"},
    {"id": 9, "time": "2026-12-10T18:15:00", "dx_call": "DL2ZZ", "frequency": 7155.0, "info": "CQ USB", "de_call": "K1AA", "dx_country": "Germany"},
]


def test_mode_guess():
    assert dxcluster.mode_for(14074, "20m", "") == ("FT8", True)
    assert dxcluster.mode_for(14025, "20m", "") == ("CW", True)
    assert dxcluster.mode_for(14250, "20m", "") == ("SSB", True)
    assert dxcluster.mode_for(14250, "20m", "rtty contest") == ("RTTY", False)


def test_spots_marked_against_log(client, lb, monkeypatch):
    monkeypatch.setattr(dxcluster, "_fetch", lambda: RAW)
    monkeypatch.setitem(dxcluster._cache, "at", 0.0)
    client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso(call="DL5XX", freq=7.155, mode="SSB"))
    assert client.get(f"/api/logbooks/{lb['id']}/spots").status_code == 409      # off until switched on in Settings
    client.put("/api/prefs", json={"spots": True})
    d = client.get(f"/api/logbooks/{lb['id']}/spots").json()
    got = {s["call"]: s for s in d["spots"]}
    assert list(got) == ["DL1ABC", "JA1XYZ", "DL2ZZ"]              # junk call dropped, one spot per call and band
    assert (got["DL1ABC"]["freq"], got["DL1ABC"]["band"], got["DL1ABC"]["mode"]) == (14.074, "20m", "FT8")
    assert got["DL1ABC"]["need"] == "band"                          # Germany worked, but not on 20m
    assert got["JA1XYZ"]["need"] == "country" and got["JA1XYZ"]["mode"] == "CW"
    assert got["DL2ZZ"]["need"] == "" and got["DL2ZZ"]["mode"] == "SSB"
    assert d["source"] == "DXSummit" and d["error"] is None
