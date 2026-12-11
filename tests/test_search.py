from app import search
from test_api import qso


def test_search_language(client, lb):
    url = f"/api/logbooks/{lb['id']}/qsos"
    for c, mode, f, qth, notes in [("LY2AB", "CW", 7.02, "Kaunas", None), ("YL2XX", "FT8", 14.074, "Riga", None),
                                   ("SP1A", "SSB", 14.2, "Szczecin", "pota"), ("T70A", "CW", 14.02, "San Marino", None)]:
        assert client.post(url, json=qso(call=c, mode=mode, freq=f, qth=qth, notes=notes)).status_code == 201

    def calls(q):
        return sorted(r["call"] for r in client.get(url, params={"q": q}).json()["items"])

    assert calls("ly OR yl") == ["LY2AB", "YL2XX"]
    assert calls("20m -ft8") == ["SP1A", "T70A"]
    assert calls("NOT (ly OR yl)") == calls("-(ly OR yl)") == ["SP1A", "T70A"]
    assert calls('"san marino"') == ["T70A"]
    assert calls("band:20m AND mode:cw") == ["T70A"]
    assert calls("call:ly*") == ["LY2AB"]
    assert calls("-notes:pota") == ["LY2AB", "T70A", "YL2XX"]   # empty notes still count as "without"
    assert calls("ly OR") == calls("(ly") == ["LY2AB"]           # half-typed input works


def test_nothing_to_search():
    assert search.where("") is None and search.where("NOT") is None and search.where('"') is None
