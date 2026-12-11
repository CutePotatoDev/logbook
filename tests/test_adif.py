import json

from app import adif

SAMPLE = """Exported by SomeLogger
<ADIF_VER:5>3.1.4 <PROGRAMID:4>Test <EOH>
<CALL:6>DL1ABC <QSO_DATE:8>20251103 <TIME_ON:4>1830 <BAND:3>20M <FREQ:9>14.074000
<MODE:3>FT8 <RST_SENT:3>-05 <RST_RCVD:3>-12 <NAME:4>Hans <GRIDSQUARE:6>JO62qm
<SIG:4>POTA <SIG_INFO:7>DE-0001 <APP_QRZLOG_STATUS:1>C <EOR>
<call:5>sp9xy <qso_date:8>20251104 <time_on:6>071502 <freq:5>7.012 <mode:2>CW <comment:11>Zażółć ok! <eor>
<CALL:4>BAD! <QSO_DATE:8>20251104 <TIME_ON:4>0700 <FREQ:5>7.012 <MODE:2>CW <EOR>
<CALL:4>OH2B <QSO_DATE:8>20251105 <TIME_ON:4>0700 <MODE:3>SSB <EOR>
"""


def test_parse_and_map():
    recs = adif.parse(SAMPLE)
    assert len(recs) == 4
    q, extra = adif.to_qso(recs[0])
    assert (q["call"], q["qso_date"], q["time_on"], q["freq"], q["band"]) == ("DL1ABC", "2025-11-03", "18:30:00", 14.074, "20M")
    assert q["qrz_status"] == "confirmed"
    assert extra == {"sig": "POTA", "sig_info": "DE-0001"}
    q2, _ = adif.to_qso(recs[1])
    assert (q2["time_on"], q2["comment"]) == ("07:15:02", "Zażółć ok!")   # length counted in characters


def test_write_roundtrip():
    row = {"call": "DL1ABC", "qso_date": "2025-11-03", "time_on": "18:30:00", "freq": 14.074, "band": "20m",
           "mode": "FT8", "notes": "private", "qrz_status": "confirmed", "qrz_upload_date": "2025-11-04",
           "extra": json.dumps({"sig": "POTA"})}
    text = adif.write([row])
    assert "<QSO_DATE:8>20251103" in text and "<TIME_ON:6>183000" in text and "<FREQ:6>14.074" in text
    assert "<NOTES:7>private" in text and "<APP_QRZLOG_STATUS:1>C" in text and "<SIG:4>POTA" in text
    q, extra = adif.to_qso(adif.parse(text)[0])
    assert q["qrz_status"] == "confirmed" and q["qrz_upload_date"] == "2025-11-04" and extra == {"sig": "POTA"}
    qrz = adif.write([row], for_qrz=True)
    assert "NOTES" not in qrz and "APP_QRZLOG_STATUS" not in qrz


def test_byte_counted_lengths():
    # "Jonas Žukauskas" is 15 characters but 16 UTF-8 bytes
    text = "<CALL:4>LY1A <NAME:16>Jonas Žukauskas <QTH:7>Vilnius <EOR>"
    rec = adif.parse(text)[0]
    assert rec["name"] == "Jonas Žukauskas" and rec["qth"] == "Vilnius"
    # spec-correct character count still works
    rec = adif.parse("<CALL:4>LY1A <NAME:15>Jonas Žukauskas <QTH:7>Vilnius <EOR>")[0]
    assert rec["name"] == "Jonas Žukauskas" and rec["qth"] == "Vilnius"
