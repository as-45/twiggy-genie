import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="session")
def client():
    with TestClient(app) as c:  # "with" runs startup, so tables exist
        yield c


@pytest.fixture
def make_token(client):
    def _make(**profile) -> str:
        body = {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500}
        body.update(profile)
        r = client.post("/api/eval/token", json=body)
        assert r.status_code == 200, r.text
        return r.json()["token"]
    return _make


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}