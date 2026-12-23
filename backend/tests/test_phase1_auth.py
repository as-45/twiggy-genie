import uuid
from datetime import timedelta

from sqlalchemy import func, select

from app.auth import issue_token
from app.db import SessionLocal
from app.models import Dish, Restaurant, User
from tests.conftest import bearer


# ---------- /api/eval/token ----------

def test_eval_token_returns_only_a_working_token(client, make_token):
    r = client.post("/api/eval/token",
                    json={"diet": "jain", "allergens": ["peanut"], "city": "Mumbai", "budget": 400})
    assert r.status_code == 200
    assert set(r.json()) == {"token"}  # exactly the contract shape

    me = client.get("/api/me", headers=bearer(r.json()["token"]))
    assert me.status_code == 200
    p = me.json()["profile"]
    assert (p["diet"], p["city"], p["allergens"], p["default_budget"]) == ("jain", "Mumbai", ["peanut"], 400)
    assert me.json()["is_test"] is True


def test_missing_budget_and_empty_allergens_use_defaults(client):
    r = client.post("/api/eval/token", json={"diet": "nonveg", "city": "Delhi"})
    assert r.status_code == 200
    p = client.get("/api/me", headers=bearer(r.json()["token"])).json()["profile"]
    assert p["default_budget"] == 500
    assert p["allergens"] == []


def test_invalid_diet_gives_clear_422(client):
    r = client.post("/api/eval/token", json={"diet": "keto", "city": "Pune"})
    assert r.status_code == 422
    assert "diet must be one of" in r.text


def test_unknown_city_gives_clear_422(client):
    r = client.post("/api/eval/token", json={"diet": "veg", "city": "Atlantis"})
    assert r.status_code == 422


def test_allergen_spellings_are_normalised_and_unknown_kept(client, make_token):
    t = make_token(allergens=["Peanuts", " groundnut ", "Tree-Nuts", "fish"])
    p = client.get("/api/me", headers=bearer(t)).json()["profile"]
    assert p["allergens"] == ["fish", "peanut", "tree_nut"]
    assert p["unverified_allergens"] == ["fish"]  # never silently dropped


def test_every_eval_call_creates_a_new_user(client, make_token):
    a = client.get("/api/me", headers=bearer(make_token())).json()["user_id"]
    b = client.get("/api/me", headers=bearer(make_token())).json()["user_id"]
    assert a != b


# ---------- token check (401) ----------

def test_missing_or_wrong_token_is_401(client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers=bearer("tg_not_a_real_token")).status_code == 401
    assert client.get("/api/me", headers={"Authorization": "Token abc"}).status_code == 401


def test_expired_token_is_401(client, make_token):
    user_id = client.get("/api/me", headers=bearer(make_token())).json()["user_id"]
    with SessionLocal() as db:
        expired, _ = issue_token(db, db.get(User, user_id), "login", timedelta(seconds=-1))
        db.commit()
    assert client.get("/api/me", headers=bearer(expired)).status_code == 401


# ---------- sign-up and login ----------

def test_signup_then_login(client):
    email = f"user_{uuid.uuid4().hex[:8]}@example.com"
    body = {"email": email, "password": "correct-horse-1", "address": "12 MG Road",
            "diet": "veg", "allergens": ["dairy"], "city": "bangalore", "budget": 600}
    r = client.post("/api/auth/signup", json=body)
    assert r.status_code == 201
    assert client.get("/api/me", headers=bearer(r.json()["token"])).json()["profile"]["city"] == "Bengaluru"

    assert client.post("/api/auth/signup", json=body).status_code == 409  # duplicate email
    ok = client.post("/api/auth/login", json={"email": email.upper(), "password": "correct-horse-1"})
    assert ok.status_code == 200
    bad = client.post("/api/auth/login", json={"email": email, "password": "wrong-password"})
    assert bad.status_code == 401


# ---------- dataset ----------

def test_dataset_is_seeded_with_original_ids():
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
        assert db.scalar(select(func.count()).select_from(Dish)) == 3000
        assert db.get(Restaurant, "R001") is not None
        assert db.get(Restaurant, "R013").is_open is False
        assert db.get(Dish, "D0001").restaurant_id == "R001"