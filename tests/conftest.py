import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("LOGBOOK_DB", str(tmp_path / "t.db"))
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def lb(client):
    r = client.post("/api/logbooks", json={"name": "Main", "callsign": "ly7ls",
                                           "my_gridsquare": "ko24pq"})
    assert r.status_code == 201, r.text
    return r.json()
