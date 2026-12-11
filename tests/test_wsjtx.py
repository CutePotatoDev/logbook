import socket
import struct
import time

from app import wsjtx


def utf8(s):
    b = s.encode()
    return struct.pack(">I", len(b)) + b


def message(kind, *fields):
    return struct.pack(">III", wsjtx.MAGIC, 3, kind) + utf8("WSJT-X") + b"".join(fields)


ADIF = ("<adif_ver:5>3.1.0 <programid:6>WSJT-X <EOH> <call:5>LY2AB <gridsquare:4>KO24 <mode:3>FT8 "
        "<rst_sent:3>-10 <rst_rcvd:3>-12 <qso_date:8>20261211 <time_on:6>101500 <qso_date_off:8>20261211 "
        "<time_off:6>101630 <band:3>20m <freq:9>14.075120 <station_callsign:5>LY7LS <my_gridsquare:6>KO24pq <EOR>")


def test_parse_messages():
    hb = wsjtx.parse(message(wsjtx.HEARTBEAT, struct.pack(">I", 3), utf8("2.7.0")))
    assert (hb["type"], hb["id"], hb["version"]) == (0, "WSJT-X", "2.7.0")
    st = wsjtx.parse(message(wsjtx.STATUS, struct.pack(">Q", 14074000), utf8("FT8"), utf8("LY2AB")))
    assert (st["dial"], st["mode"], st["dx"]) == (14074000, "FT8", "LY2AB")
    assert wsjtx.parse(b"junk") is None and wsjtx.parse(message(wsjtx.LOGGED_ADIF)[:-2]) is None


def test_logged_qso_arrives_over_udp(client, lb):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:            # a free port for the test
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    assert client.get("/api/wsjtx").json()["config"] == {"enabled": False, "port": 2237}   # off until switched on
    v = client.put("/api/wsjtx", json={"enabled": True, "port": port}).json()
    assert v["status"]["listening"] and v["status"]["error"] is None
    send = lambda data: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(data, ("127.0.0.1", port))
    send(message(wsjtx.HEARTBEAT, struct.pack(">I", 3), utf8("2.7.0")))
    send(message(wsjtx.LOGGED_ADIF, utf8(ADIF)))
    for _ in range(50):
        st = client.get("/api/wsjtx").json()["status"]
        if st["logged"]:
            break
        time.sleep(.1)
    assert st["connected"] and (st["client"], st["version"]) == ("WSJT-X", "2.7.0")
    assert st["last"]["call"] == "LY2AB" and st["last"]["logbook"] == "Main"
    q = client.get(f"/api/logbooks/{lb['id']}/qsos").json()["items"][0]
    assert (q["call"], q["time_on"], q["time_off"], q["band"], q["rst_rcvd"]) == ("LY2AB", "10:15:00", "10:16:30", "20m", "-12")
    send(message(wsjtx.LOGGED_ADIF, utf8(ADIF)))                           # the same QSO again: not logged twice
    for _ in range(50):
        st = client.get("/api/wsjtx").json()["status"]
        if st["error"]:
            break
        time.sleep(.1)
    assert "already in" in st["error"] and st["logged"] == 1
    assert client.put("/api/wsjtx", json={"enabled": False, "port": port}).json()["status"]["listening"] is False
