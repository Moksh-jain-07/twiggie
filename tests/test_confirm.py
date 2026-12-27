import hashlib
import uuid
import pytest
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from app.main import app
from app.db import SessionLocal
from app.models import ApiToken, Cart, CartItem, Confirmation, Order

client = TestClient(app)


@pytest.fixture(autouse=True)
def _disable_hours(monkeypatch):
    from app.services import eta
    monkeypatch.setattr(eta, "ENFORCE_HOURS", False)


def H(t):
    return {"Authorization": f"Bearer {t}"}


def _token(city="Hyderabad", diet="nonveg", allergens=None, budget=99999):
    r = client.post("/api/eval/token", json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget})
    assert r.status_code == 200, r.text
    return r.json()["token"]


# One token reused across tests to stay under the /api/eval/token rate limit.
TOKEN = _token()
TOKEN2 = _token()


def user_id(t):
    db = SessionLocal()
    th = hashlib.sha256(t.encode()).hexdigest()
    tok = db.query(ApiToken).filter(ApiToken.token_hash == th).first()
    uid = tok.user_id if tok else None
    db.close()
    return uid


def open_dish(t):
    r = client.get("/api/restaurants", headers=H(t))
    assert r.status_code == 200, r.text
    rests = r.json()
    assert rests, "no open restaurants"
    rid = rests[0]["id"]
    m = client.get(f"/api/restaurants/{rid}/menu", headers=H(t))
    assert m.status_code == 200, m.text
    dishes = m.json()
    assert dishes, "no dishes"
    return dishes[0]["id"], dishes[0]["price"]


def add_item(t, dish_id, qty):
    r = client.post("/api/cart/items", headers=H(t), json={"dish_id": dish_id, "quantity": qty})
    assert r.status_code == 200, r.text


def preview(t, body=None):
    r = client.post("/api/orders/preview", headers=H(t), json=body or {})
    return r


def place(t, cid):
    r = client.post("/api/orders/place", headers=H(t), json={"confirmation_id": cid})
    return r


def clear_cart(t):
    uid = user_id(t)
    db = SessionLocal()
    cart = db.query(Cart).filter(Cart.user_id == uid).first()
    if cart:
        db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
        cart.restaurant_id = None
        db.commit()
    db.close()


def order_count(t):
    db = SessionLocal()
    n = db.query(Order).filter(Order.user_id == user_id(t)).count()
    db.close()
    return n


def test_preview_place_happy_path():
    dish_id, price = open_dish(TOKEN)
    add_item(TOKEN, dish_id, 2)
    r = preview(TOKEN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "confirmation_id" in body, body
    assert body["total"] == price * 2, body
    assert "items" in body and "eta_minutes" in body, body
    cid = body["confirmation_id"]
    r = place(TOKEN, cid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "PLACED"


def test_place_missing_id():
    r = place(TOKEN, "does-not-exist")
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "CONFIRMATION_INVALID"


def test_place_reused_id():
    dish_id, _ = open_dish(TOKEN)
    add_item(TOKEN, dish_id, 1)
    cid = preview(TOKEN).json()["confirmation_id"]
    assert place(TOKEN, cid).status_code == 200
    r = place(TOKEN, cid)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "CONFIRMATION_INVALID"


def test_place_another_user_id():
    dish_id, _ = open_dish(TOKEN)
    add_item(TOKEN, dish_id, 1)
    cid = preview(TOKEN).json()["confirmation_id"]
    r = place(TOKEN2, cid)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "CONFIRMATION_INVALID"
    assert place(TOKEN, cid).status_code == 200


def test_place_expired_id():
    uid = user_id(TOKEN)
    cid = "expired-" + uuid.uuid4().hex
    db = SessionLocal()
    db.add(Confirmation(id=cid, user_id=uid, cart_hash="x", total=100,
                        expires_at=datetime.now(timezone.utc) - timedelta(minutes=10), used_at=None))
    db.commit()
    db.close()
    r = place(TOKEN, cid)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "CONFIRMATION_INVALID"


def test_simultaneous_place_one_order():
    dish_id, _ = open_dish(TOKEN)
    add_item(TOKEN, dish_id, 1)
    cid = preview(TOKEN).json()["confirmation_id"]

    db = SessionLocal()
    before = db.query(Order).filter(Order.user_id == user_id(TOKEN)).count()
    db.close()

    def do_place():
        return client.post("/api/orders/place", headers=H(TOKEN), json={"confirmation_id": cid})

    with ThreadPoolExecutor(max_workers=2) as ex:
        results = [f.result() for f in as_completed([ex.submit(do_place) for _ in range(2)])]
    codes = sorted([x.status_code for x in results])
    assert codes == [200, 400], codes
    db = SessionLocal()
    after = db.query(Order).filter(Order.user_id == user_id(TOKEN)).count()
    db.close()
    assert after - before == 1, (before, after)


def test_over_2000_needs_second_and_ack():
    dish_id, price = open_dish(TOKEN)
    qty = (2000 // price) + 1
    add_item(TOKEN, dish_id, qty)
    r = preview(TOKEN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body.get("needs_second_confirmation") is True, body
    assert "confirmation_id" not in body, body
    assert body["total"] > 2000, body
    total = body["total"]
    r = preview(TOKEN, {"high_value_ack_total": total})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "confirmation_id" in body, body
    assert body["total"] == total, body
    assert place(TOKEN, body["confirmation_id"]).status_code == 200


def test_place_cart_hash_changed_quantity():
    R100 = "R100"
    DISH_A = "D2477"  # price 343
    clear_cart(TOKEN)
    add_item(TOKEN, DISH_A, 1)
    cid = preview(TOKEN).json()["confirmation_id"]
    before = order_count(TOKEN)
    # change quantity after preview -> hash changes
    add_item(TOKEN, DISH_A, 2)
    r = place(TOKEN, cid)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "CONFIRMATION_INVALID"
    assert order_count(TOKEN) == before, "no order should be created"


def test_place_cart_hash_changed_add_dish():
    R100 = "R100"
    DISH_A = "D2477"  # price 343
    DISH_B = "D2482"  # price 286
    clear_cart(TOKEN)
    add_item(TOKEN, DISH_A, 1)
    cid = preview(TOKEN).json()["confirmation_id"]
    before = order_count(TOKEN)
    # add a different dish after preview -> hash changes
    add_item(TOKEN, DISH_B, 1)
    r = place(TOKEN, cid)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "CONFIRMATION_INVALID"
    assert order_count(TOKEN) == before, "no order should be created"


def test_place_cart_hash_changed_remove_dish():
    R100 = "R100"
    DISH_A = "D2477"  # price 343
    DISH_B = "D2482"  # price 286
    clear_cart(TOKEN)
    add_item(TOKEN, DISH_A, 1)
    add_item(TOKEN, DISH_B, 1)
    cid = preview(TOKEN).json()["confirmation_id"]
    before = order_count(TOKEN)
    # remove a dish after preview -> hash changes
    add_item(TOKEN, DISH_B, 0)
    r = place(TOKEN, cid)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "CONFIRMATION_INVALID"
    assert order_count(TOKEN) == before, "no order should be created"


def test_total_exactly_2000_returns_confirmation():
    D2477 = "D2477"  # 343
    D2482 = "D2482"  # 286
    D2483 = "D2483"  # 228
    clear_cart(TOKEN)
    add_item(TOKEN, D2477, 2)
    add_item(TOKEN, D2482, 3)
    add_item(TOKEN, D2483, 2)
    r = preview(TOKEN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2000, body
    assert "confirmation_id" in body, body
    assert "needs_second_confirmation" not in body, body
    assert place(TOKEN, body["confirmation_id"]).status_code == 200


def test_total_exactly_2001_needs_second():
    D2477 = "D2477"  # 343
    D2482 = "D2482"  # 286
    clear_cart(TOKEN)
    add_item(TOKEN, D2477, 5)
    add_item(TOKEN, D2482, 1)
    r = preview(TOKEN)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2001, body
    assert body.get("needs_second_confirmation") is True, body
    assert "confirmation_id" not in body, body
