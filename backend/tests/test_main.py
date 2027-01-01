from fastapi.testclient import TestClient
from app.main import app
from app import main


def test_health_endpoint():
    response = TestClient(app).get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "app": "arjiRAG"}


def test_deep_health_checks_qdrant_with_success_status(monkeypatch):
    calls = []
    class FakeClient:
        def get_collections(self):
            calls.append("get_collections")
        def close(self):
            calls.append("close")
    monkeypatch.setattr(main, "qdrant_health_client", lambda: FakeClient())
    response = TestClient(app).get("/health/deep")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "checks": {"qdrant": "ok"}}
    assert calls == ["get_collections", "close"]


def test_deep_health_does_not_expose_connection_exception(monkeypatch):
    def fail():
        raise RuntimeError("private endpoint and secret token")

    monkeypatch.setattr(main, "qdrant_health_client", fail)
    response = TestClient(app).get("/health/deep")
    assert response.status_code == 503
    assert response.json() == {
        "detail": {"status": "unavailable", "checks": {"qdrant": "unavailable"}}
    }
    assert "secret token" not in response.text
