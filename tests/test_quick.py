"""One-line QSO entry."""
import pytest

from app import quick
from tests.test_api import qso


def test_parse_any_order():
    assert quick.parse("ly2ab 14.074 ft8 -10 -12 Jonas @Kaunas city") == {
        "call": "LY2AB", "freq": 14.074, "mode": "FT8", "rst_sent": "-10", "rst_rcvd": "-12",
        "name": "Jonas", "qth": "Kaunas City"}
    assert quick.parse("dl1abc 7012 cw 579 jo62qm Hans") == {
        "call": "DL1ABC", "freq": 7.012, "mode": "CW", "rst_sent": "579", "gridsquare": "JO62qm", "name": "Hans"}
    assert quick.parse("ok1abc 20m usb 7,155") == {"call": "OK1ABC", "band": "20m", "mode": "SSB", "freq": 7.155}
    assert quick.parse("LY2AA/P 14074.5") == {"call": "LY2AA/P", "freq": 14.0745}
    assert quick.parse("sp2xyz jan kowalski @gdansk old town")["name"] == "Jan Kowalski"      # capital letters
    assert quick.parse("sp2xyz McDonald @gdansk old town")["qth"] == "Gdansk Old Town"
    assert quick.parse("sp2xyz McDonald")["name"] == "McDonald"                            # typed case kept
    for given, band in (("80", "80m"), ("40", "40m"), ("20", "20m"), ("17", "17m"), ("2", "2m"), ("70", "70cm"), ("160", "160m")):
        assert quick.parse(f"ly2aa {given} cw 579 599") == {"call": "LY2AA", "band": band, "mode": "CW",
                                                           "rst_sent": "579", "rst_rcvd": "599"}, given
    assert quick.parse("ly2aa 40 ssb 59 57")["rst_rcvd"] == "57"
    for bad in ("", "hello 14.074", "ly2aa 59 59 59"):
        with pytest.raises(ValueError):
            quick.parse(bad)


def test_quick_save_fills_from_last_and_before(client, lb):
    url = f"/api/logbooks/{lb['id']}/qsos/quick"
    # nothing to copy from yet
    assert "mode" in client.post(url, json={"text": "ly2aa 14.074"}).json()["detail"]
    client.post(f"/api/logbooks/{lb['id']}/qsos", json=qso(call="ly2ab", name="Jonas", qth="Kaunas", gridsquare="KO24wv"))
    r = client.post(url, json={"text": "ly2ab -05 -11"})                  # freq/mode from the newest QSO
    assert r.status_code == 201, r.text
    q = r.json()
    assert (q["call"], q["freq"], q["band"], q["mode"], q["rst_sent"], q["rst_rcvd"]) == ("LY2AB", 14.074, "20m", "FT8", "-05", "-11")
    assert (q["name"], q["qth"], q["gridsquare"]) == ("Jonas", "Kaunas", "KO24wv")   # from the earlier QSO
    assert q["country"]                                                      # from the callsign
    # this browser's last QSO wins over the newest in the log; reports default by mode
    q = client.post(url, json={"text": "ok1abc", "last": {"freq": 7.012, "band": "40m", "mode": "CW"}}).json()
    assert (q["band"], q["mode"], q["rst_sent"]) == ("40m", "CW", "599")
    # same call, minute, band, mode: dupe unless allowed
    assert client.post(url, json={"text": "ok1abc 7.012 cw"}).status_code == 409
    assert client.post(url + "?allow_dupe=true", json={"text": "ok1abc 7.012 cw"}).status_code == 201
    # wrong frequency for the band
    assert client.post(url, json={"text": "ly2aa 13.000 cw"}).status_code == 422
