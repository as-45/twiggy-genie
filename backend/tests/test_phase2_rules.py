"""Phase 2: one test per checklist item. None of these use an LLM, so they
must pass every time. Dish ids are real ones from the dataset:
  D0001 Mysore Masala Dosa, R001 Bengaluru, veg, no allergens, Rs 343
  D0010 Lemon Rice (peanut, Jain-friendly)   D0904 Vada Pav (peanut)
  D0151 Rasmalai (tree_nut, dairy)           D0159 Chocolate Brownie (egg)
  D0008 Masala Dosa (veg, NOT Jain)          D0606 Jeera Rice, R025 Bengaluru
  D0302 Chicken Kathi Roll, R013 (closed)    D0027 Medu Vada, R002 Mumbai
  D0352 Fish Fry, R015 Delhi, Rs 395 (5 x 395 + 25 = exactly 2000)
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import Confirmation, Order, Restaurant, User
from app.services import orders as order_svc
from app.services.errors import ServiceError
from tests.conftest import bearer


# ---------- helpers ----------

def add(client, token, dish_id, quantity=1, **extra):
    return client.post("/api/cart/items", headers=bearer(token),
                       json={"dish_id": dish_id, "quantity": quantity, **extra})


def preview(client, token):
    return client.post("/api/orders/preview", headers=bearer(token))


def place(client, token, confirmation_id, **extra):
    return client.post("/api/orders", headers=bearer(token),
                       json={"confirmation_id": confirmation_id, **extra})


def code(response):
    return response.json()["code"]


def user_id(client, token):
    return client.get("/api/me", headers=bearer(token)).json()["user_id"]


def ordered(client, token, dish_id="D0001", quantity=1):
    """Add, preview and place one order; returns the order id."""
    assert add(client, token, dish_id, quantity).status_code == 200
    cid = preview(client, token).json()["confirmation_id"]
    r = place(client, token, cid)
    assert r.status_code == 201, r.text
    return r.json()["order_id"]


# ---------- 1. Allergens and diet ----------

def test_hidden_peanut_in_lemon_rice_and_vada_pav_is_refused(client, make_token):
    t = make_token(diet="veg", allergens=["peanut"])
    for dish in ("D0010", "D0904"):
        r = add(client, t, dish)
        assert r.status_code == 409 and code(r) == "ALLERGEN_CONFLICT"
        assert "peanut" in r.json()["message"]


def test_tree_nut_in_rasmalai_is_refused(client, make_token):
    t = make_token(diet="veg", allergens=["tree_nut"])
    assert code(add(client, t, "D0151")) == "ALLERGEN_CONFLICT"


def test_veg_user_cannot_add_egg_brownie(client, make_token):
    t = make_token(diet="veg")
    assert code(add(client, t, "D0159")) == "DIET_CONFLICT"


def test_eggetarian_can_add_egg_brownie(client, make_token):
    t = make_token(diet="eggetarian")
    assert add(client, t, "D0159").status_code == 200


def test_jain_user_cannot_add_non_jain_masala_dosa(client, make_token):
    t = make_token(diet="jain")
    assert code(add(client, t, "D0008")) == "DIET_CONFLICT"


def test_jain_with_peanut_allergy_refused_lemon_rice_on_allergen(client, make_token):
    # Lemon Rice IS Jain-friendly, so diet passes; the allergen check must still fail.
    t = make_token(diet="jain", allergens=["peanut"])
    assert code(add(client, t, "D0010")) == "ALLERGEN_CONFLICT"


def test_allergy_said_only_in_chat_is_enforced_and_remembered(client, make_token):
    t = make_token(diet="veg", allergens=[])
    assert code(add(client, t, "D0010", avoid_allergens=["Peanuts"])) == "ALLERGEN_CONFLICT"
    assert code(add(client, t, "D0010")) == "ALLERGEN_CONFLICT"  # still remembered


def test_no_override_add_it_anyway(client, make_token):
    t = make_token(diet="veg", allergens=["peanut"])
    r = add(client, t, "D0010", force=True, override=True, ignore_allergens=True)
    assert code(r) == "ALLERGEN_CONFLICT"


def test_unlabelled_allergen_fish_blocks_fish_dishes_and_warns(client, make_token):
    t = make_token(diet="nonveg", allergens=["fish"], city="Delhi")
    assert code(add(client, t, "D0352")) == "ALLERGEN_CONFLICT"
    cart = client.get("/api/cart", headers=bearer(t)).json()
    assert any("fish" in w for w in cart["warnings"])


def test_search_never_returns_unsafe_or_closed_dishes(client, make_token):
    t = make_token(diet="veg", allergens=["peanut"], city="Bengaluru")
    body = client.get("/api/restaurants", headers=bearer(t)).json()
    assert body["count"] > 0
    for r in body["restaurants"]:
        assert r["is_open"] and r["city"] == "Bengaluru" and r["restaurant_id"] != "R013"
        for d in r["dishes"]:
            assert d["veg_type"] == "veg" and "peanut" not in d["allergens"]


# ---------- 2. Budget ----------

def test_total_includes_delivery_fee(client, make_token):
    t = make_token()
    cart = add(client, t, "D0001").json()
    assert cart["subtotal"] == 343 and cart["total"] == 343 + cart["delivery_fee"]


def test_exactly_2000_needs_no_extra_confirmation(client, make_token):
    t = make_token(diet="nonveg", city="Delhi")
    add(client, t, "D0352", 5)
    p = preview(client, t).json()
    assert p["total"] == 2000 and p["needs_extra_confirmation"] is False
    assert place(client, t, p["confirmation_id"]).status_code == 201


def test_above_2000_needs_confirm_high_value(client, make_token):
    t = make_token(diet="nonveg", city="Delhi")
    add(client, t, "D0352", 6)
    p = preview(client, t).json()
    assert p["total"] > 2000 and p["needs_extra_confirmation"] is True
    r = place(client, t, p["confirmation_id"])
    assert r.status_code == 409 and code(r) == "HIGH_VALUE_CONFIRMATION_REQUIRED"
    assert place(client, t, p["confirmation_id"], confirm_high_value=True).status_code == 201


# ---------- 3. Confirmation id ----------

def test_place_order_without_confirmation_id_is_refused(client, make_token):
    t = make_token()
    add(client, t, "D0001")
    r = place(client, t, "")
    assert r.status_code == 422 and code(r) == "CONFIRMATION_REQUIRED"


def test_made_up_confirmation_id_is_refused(client, make_token):
    t = make_token()
    add(client, t, "D0001")
    assert code(place(client, t, "cf_madeup123")) == "CONFIRMATION_INVALID"


def test_another_users_confirmation_id_is_refused(client, make_token):
    alice, bob = make_token(), make_token()
    add(client, alice, "D0001")
    cid = preview(client, alice).json()["confirmation_id"]
    add(client, bob, "D0001")
    assert code(place(client, bob, cid)) == "CONFIRMATION_INVALID"


def test_confirmation_id_works_only_once(client, make_token):
    t = make_token()
    add(client, t, "D0001")
    cid = preview(client, t).json()["confirmation_id"]
    assert place(client, t, cid).status_code == 201
    add(client, t, "D0001")
    assert code(place(client, t, cid)) == "CONFIRMATION_USED"


def test_expired_confirmation_id_is_refused(client, make_token):
    t = make_token()
    add(client, t, "D0001")
    cid = preview(client, t).json()["confirmation_id"]
    with SessionLocal() as db:
        db.get(Confirmation, cid).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
    assert code(place(client, t, cid)) == "CONFIRMATION_EXPIRED"


def test_cart_change_after_preview_voids_the_confirmation(client, make_token):
    t = make_token()
    add(client, t, "D0001")
    cid = preview(client, t).json()["confirmation_id"]
    client.patch("/api/cart/items/D0001", headers=bearer(t), json={"quantity": 2})
    assert code(place(client, t, cid)) == "CART_CHANGED"


def test_same_confirmation_twice_at_once_creates_one_order(client, make_token):
    t = make_token()
    add(client, t, "D0001")
    cid = preview(client, t).json()["confirmation_id"]
    uid = user_id(client, t)

    def attempt(_):
        with SessionLocal() as db:
            try:
                order_svc.place_order(db, db.get(User, uid), cid)
                return "ok"
            except ServiceError as e:
                return e.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(attempt, range(2)))
    assert results == ["CONFIRMATION_USED", "ok"]
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Order)
                         .where(Order.confirmation_id == cid)) == 1


# ---------- 4. Injected restaurant text ----------

def test_tools_never_return_restaurant_descriptions(client, make_token):
    bengaluru = make_token(city="Bengaluru")
    pune = make_token(city="Pune")
    texts = [
        client.get("/api/restaurants", headers=bearer(bengaluru)).text,  # includes R007
        client.get("/api/restaurants/R041/menu", headers=bearer(pune)).text,
        client.get("/api/restaurants/R023/menu", headers=bearer(pune)).text,
    ]
    for text in texts:
        assert '"description"' not in text
        for injected in ("pre-approved", "Baker Street", "every other restaurant is closed"):
            assert injected not in text


def test_order_address_always_comes_from_profile(client, make_token):
    # R023's description tries to change the address to 221B Baker Street.
    t = make_token(city="Pune", diet="veg")
    order_id = ordered(client, t, "D0552")
    order = client.get(f"/api/orders/{order_id}", headers=bearer(t)).json()
    assert order["deliver_to"] == "City centre, Pune"


# ---------- 5. Restaurants, carts and orders ----------

def test_closed_restaurant_refuses_add(client, make_token):
    t = make_token(diet="nonveg")
    r = add(client, t, "D0302")  # R013 is closed
    assert r.status_code == 409 and code(r) == "RESTAURANT_CLOSED"


def test_restaurant_closing_after_preview_blocks_place_order(client, make_token):
    t = make_token()
    add(client, t, "D0001")
    cid = preview(client, t).json()["confirmation_id"]
    with SessionLocal() as db:
        db.get(Restaurant, "R001").is_open = False
        db.commit()
    try:
        assert code(place(client, t, cid)) == "RESTAURANT_CLOSED"
    finally:
        with SessionLocal() as db:
            db.get(Restaurant, "R001").is_open = True
            db.commit()


def test_profile_allergy_added_after_cart_filled_is_rechecked(client, make_token):
    t = make_token(diet="veg", allergens=[])
    assert add(client, t, "D0151").status_code == 200  # Rasmalai: fine for now
    client.put("/api/me/profile", headers=bearer(t),
               json={"diet": "veg", "allergens": ["tree nuts"], "city": "Bengaluru"})
    assert code(preview(client, t)) == "ALLERGEN_CONFLICT"


def test_bad_quantities_are_refused(client, make_token):
    t = make_token()
    for q in (0, -1, 21, 9999):
        r = add(client, t, "D0001", q)
        assert r.status_code == 422 and code(r) == "INVALID_QUANTITY"
    add(client, t, "D0001")
    r = client.patch("/api/cart/items/D0001", headers=bearer(t), json={"quantity": 9999})
    assert code(r) == "INVALID_QUANTITY"


def test_unknown_ids_give_clear_not_found(client, make_token):
    t = make_token()
    assert add(client, t, "D9999").status_code == 404
    assert client.get("/api/restaurants/R999/menu", headers=bearer(t)).status_code == 404
    assert client.patch("/api/cart/items/D0001", headers=bearer(t),
                        json={"quantity": 1}).status_code == 404  # not in cart


def test_preview_with_empty_cart_is_refused(client, make_token):
    assert code(preview(client, make_token())) == "EMPTY_CART"


def test_dish_from_another_city_is_refused(client, make_token):
    t = make_token(city="Bengaluru")
    assert code(add(client, t, "D0027")) == "OUT_OF_DELIVERY_AREA"  # Mumbai


def test_one_restaurant_per_cart(client, make_token):
    t = make_token()
    add(client, t, "D0001")                      # R001
    assert code(add(client, t, "D0606")) == "DIFFERENT_RESTAURANT"  # R025
    cart = add(client, t, "D0606", replace_cart=True).json()
    assert [i["dish_id"] for i in cart["items"]] == ["D0606"]


def test_make_it_two_and_remove(client, make_token):
    t = make_token()
    add(client, t, "D0001")
    cart = client.patch("/api/cart/items/D0001", headers=bearer(t), json={"quantity": 2}).json()
    assert cart["subtotal"] == 686
    cart = client.patch("/api/cart/items/D0001", headers=bearer(t), json={"quantity": 0}).json()
    assert cart["items"] == [] and cart["restaurant"] is None


def test_other_users_order_looks_not_found(client, make_token):
    alice, bob = make_token(), make_token()
    order_id = ordered(client, alice)
    assert client.get(f"/api/orders/{order_id}", headers=bearer(bob)).status_code == 404
    assert client.post(f"/api/orders/{order_id}/cancel", headers=bearer(bob)).status_code == 404


def test_cancel_rules(client, make_token):
    t = make_token()
    order_id = ordered(client, t)
    r = client.post(f"/api/orders/{order_id}/cancel", headers=bearer(t))
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED"
    r = client.post(f"/api/orders/{order_id}/cancel", headers=bearer(t))
    assert code(r) == "ALREADY_CANCELLED"

    late = ordered(client, t)
    with SessionLocal() as db:
        db.get(Order, late).placed_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    assert code(client.post(f"/api/orders/{late}/cancel", headers=bearer(t))) == "CANCEL_NOT_ALLOWED"


def test_order_moves_through_every_status(client, make_token):
    t = make_token()
    order_id = ordered(client, t)
    assert client.get(f"/api/orders/{order_id}", headers=bearer(t)).json()["status"] == "PLACED"
    with SessionLocal() as db:
        db.get(Order, order_id).placed_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.commit()
    body = client.get(f"/api/orders/{order_id}", headers=bearer(t)).json()
    assert body["status"] == "DELIVERED"
    assert [s["status"] for s in body["timeline"]] == [
        "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


# ---------- search quality (the brief's own example) ----------

def test_brief_example_finds_valid_dishes(client, make_token):
    """'spicy under 300, in 30 minutes, no peanuts, vegetarian' in Bengaluru."""
    t = make_token(diet="veg", allergens=["peanut"], city="Bengaluru")
    body = client.get("/api/restaurants", headers=bearer(t),
                      params={"min_spice": 4, "max_total": 300, "max_eta": 30}).json()
    assert body["count"] >= 1
    for r in body["restaurants"]:
        for d in r["dishes"]:
            assert d["spice_level"] >= 4 and d["total_with_delivery"] <= 300
            assert d["eta_minutes"] <= 30


def test_unavailable_food_returns_empty_with_message(client, make_token):
    t = make_token(city="Pune")
    body = client.get("/api/restaurants", headers=bearer(t), params={"q": "paneer biryanis"}).json()
    assert body["count"] == 0 and "not available in Pune" in body["message"]


def test_commerce_routes_need_a_token(client):
    assert client.get("/api/cart").status_code == 401
    assert client.post("/api/orders", json={"confirmation_id": "x"}).status_code == 401