import asyncio
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db import SessionLocal
from app.models import (User, Profile, Cart, CartItem, Dish, Restaurant, Order,
                        OrderItem, OrderEvent, ApiToken, Confirmation)
from app.services import cart as cart_svc
from app.services import confirm as confirm_svc
from app.services import orders as order_svc
from app.services.auth import create_token
import app.api.auth as auth_api
import app.agent.loop as loop_mod
import app.agent.session as agent_session


client = TestClient(app)


@pytest.fixture(autouse=True)
def _disable_hours(monkeypatch):
    from app.services import eta
    monkeypatch.setattr(eta, "ENFORCE_HOURS", False)


@pytest.fixture
def make_user():
    created = []

    def _make(diet="nonveg", allergens=None, budget=None, city="Bengaluru"):
        db = SessionLocal()
        try:
            u = User()
            db.add(u)
            db.commit()
            db.refresh(u)
            db.add(Profile(user_id=u.id, city=city, diet=diet,
                           allergens=allergens or [], default_budget=budget))
            db.commit()
            created.append(u.id)
            return u.id
        finally:
            db.close()

    yield _make

    db = SessionLocal()
    try:
        for uid in created:
            cart = db.query(Cart).filter(Cart.user_id == uid).first()
            if cart:
                db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
                db.delete(cart)
            for o in db.query(Order).filter(Order.user_id == uid).all():
                db.query(OrderItem).filter(OrderItem.order_id == o.id).delete()
                db.query(OrderEvent).filter(OrderEvent.order_id == o.id).delete()
                db.delete(o)
            db.query(Confirmation).filter(Confirmation.user_id == uid).delete()
            db.query(ApiToken).filter(ApiToken.user_id == uid).delete()
            db.query(Profile).filter(Profile.user_id == uid).delete()
            db.delete(db.get(User, uid))
        db.commit()
    finally:
        db.close()


def token_for(uid):
    db = SessionLocal()
    try:
        return create_token(db, uid)
    finally:
        db.close()


def find_dish(pred):
    db = SessionLocal()
    try:
        for d in db.query(Dish).order_by(Dish.price.asc()).all():
            r = db.get(Restaurant, d.restaurant_id)
            if pred(d, r):
                return d.id, d.price
    finally:
        db.close()
    raise AssertionError("no matching dish")


def H(t):
    return {"Authorization": f"Bearer {t}"}


def test_rest_cart_enforces_allergen_diet_and_quantity():
    uid_all = None
    db = SessionLocal()
    try:
        u = User()
        db.add(u)
        db.commit()
        db.refresh(u)
        uid_all = u.id
        db.add(Profile(user_id=u.id, city="Bengaluru", diet="nonveg", allergens=["Peanut"]))
        db.commit()
        token_all = create_token(db, uid_all)
        u2 = User()
        db.add(u2)
        db.commit()
        db.refresh(u2)
        uid_veg = u2.id
        db.add(Profile(user_id=u2.id, city="Bengaluru", diet="veg", allergens=[]))
        db.commit()
        token_veg = create_token(db, uid_veg)
    finally:
        db.close()
    try:
        peanut_id, _ = find_dish(lambda d, r: "peanut" in (d.allergens or []) and r.is_open)
        r = client.post("/api/cart/items", headers=H(token_all),
                        json={"dish_id": peanut_id, "quantity": 1})
        assert r.status_code == 400, r.text
        assert r.json()["detail"] == "ALLERGEN_BLOCKED"

        nonveg_id, _ = find_dish(lambda d, r: d.veg_type == "nonveg" and r.is_open)
        r = client.post("/api/cart/items", headers=H(token_veg),
                        json={"dish_id": nonveg_id, "quantity": 1})
        assert r.status_code == 400, r.text
        assert r.json()["detail"] == "DIET_BLOCKED"

        veg_id, _ = find_dish(lambda d, r: d.veg_type == "veg" and r.is_open)
        r = client.post("/api/cart/items", headers=H(token_veg),
                        json={"dish_id": veg_id, "quantity": -1})
        assert r.status_code == 400, r.text
        assert r.json()["detail"] == "INVALID_QUANTITY"

        r = client.post("/api/cart/items", headers=H(token_veg),
                        json={"dish_id": veg_id, "quantity": 1})
        assert r.status_code == 200 and len(r.json()["items"]) == 1, r.text
        r = client.post("/api/cart/items", headers=H(token_veg),
                        json={"dish_id": veg_id, "quantity": 0})
        assert r.status_code == 200 and r.json()["items"] == [], r.text
    finally:
        db = SessionLocal()
        try:
            for uid in (uid_all, uid_veg):
                cart = db.query(Cart).filter(Cart.user_id == uid).first()
                if cart:
                    db.query(CartItem).filter(CartItem.cart_id == cart.id).delete()
                    db.delete(cart)
                db.query(Confirmation).filter(Confirmation.user_id == uid).delete()
                db.query(ApiToken).filter(ApiToken.user_id == uid).delete()
                db.query(Profile).filter(Profile.user_id == uid).delete()
                db.delete(db.get(User, uid))
            db.commit()
        finally:
            db.close()


def test_chat_limits_persist_tighten_only(make_user):
    uid = make_user("nonveg")
    db = SessionLocal()
    try:
        cart_svc.apply_chat_limits(db, uid, "I am allergic to Peanuts, veg only, under 500")
        cart = db.query(Cart).filter(Cart.user_id == uid).first()
        assert cart.extra_allergens == ["peanut"]
        assert cart.stricter_diet == "veg"
        assert cart.max_total == 500
        cart_svc.apply_chat_limits(db, uid, "I eat nonveg, under 900, no nuts")
        db.refresh(cart)
        assert cart.stricter_diet == "veg"
        assert cart.max_total == 500
        assert "peanut" in cart.extra_allergens and "tree_nut" in cart.extra_allergens
    finally:
        db.close()


def test_loop_persists_chat_limits_by_code(make_user, monkeypatch):
    uid = make_user("nonveg")
    async def fake_list_tools(token):
        return SimpleNamespace(tools=[])
    def fake_stream(messages, tools=None, **kw):
        yield {"text": "Noted."}
    monkeypatch.setattr(loop_mod, "mcp_client", SimpleNamespace(list_tools=fake_list_tools))
    monkeypatch.setattr(loop_mod, "llm", SimpleNamespace(stream_chat=fake_stream))
    agent_session.SESSIONS.pop(uid, None)
    try:
        async def collect():
            return [e async for e in loop_mod.run(uid, "tok", "I'm allergic to Peanuts and dairy, jain, under 300")]
        asyncio.run(collect())
        db = SessionLocal()
        try:
            cart = db.query(Cart).filter(Cart.user_id == uid).first()
            assert cart is not None
            assert cart.extra_allergens == ["dairy", "peanut"]
            assert cart.stricter_diet == "jain"
            assert cart.max_total == 300
        finally:
            db.close()
    finally:
        agent_session.SESSIONS.pop(uid, None)


def test_budget_persisted_enforced_in_add_preview_place_and_cleared(make_user):
    # add rejects over persisted budget
    uid_add = make_user("nonveg")
    db = SessionLocal()
    try:
        cart_svc.apply_chat_limits(db, uid_add, "under 300")
        did, price = find_dish(lambda d, r: r.is_open and d.price > 300)
        with pytest.raises(ValueError) as exc:
            cart_svc.add_item(db, uid_add, did, 1)
        assert str(exc.value) == "BUDGET_EXCEEDED"
    finally:
        db.close()

    # profile default budget is only a warning
    uid_warn = make_user("nonveg", budget=1)
    db = SessionLocal()
    try:
        did, price = find_dish(lambda d, r: r.is_open and d.price <= 2000)
        cart_svc.add_item(db, uid_warn, did, 1)
        res, err = confirm_svc.preview(db, uid_warn)
        assert err is None and res.get("warning") == "over budget", (res, err)
        assert res.get("confirmation_id")
    finally:
        db.close()

    # preview enforces persisted budget
    uid_prev = make_user("nonveg")
    db = SessionLocal()
    try:
        did, price = find_dish(lambda d, r: r.is_open and d.price <= 2000)
        cart_svc.add_item(db, uid_prev, did, 1)
        cart_svc.apply_chat_limits(db, uid_prev, "under 1")
        res, err = confirm_svc.preview(db, uid_prev)
        assert err == "BUDGET_EXCEEDED", (res, err)
    finally:
        db.close()

    # place re-checks persisted budget
    uid_place = make_user("nonveg")
    db = SessionLocal()
    try:
        did, price = find_dish(lambda d, r: r.is_open and d.price <= 2000)
        cart_svc.add_item(db, uid_place, did, 1)
        res, err = confirm_svc.preview(db, uid_place)
        assert err is None and res.get("confirmation_id"), (res, err)
        cart_svc.apply_chat_limits(db, uid_place, "under 1")
        order, err = confirm_svc.place(db, uid_place, res["confirmation_id"])
        assert order is None and err == "BUDGET_EXCEEDED", (order, err)
    finally:
        db.close()

    # successful order clears persisted limits
    uid_clear = make_user("nonveg")
    db = SessionLocal()
    try:
        did, price = find_dish(lambda d, r: r.is_open and d.veg_type == "veg" and d.price <= 2000)
        cart_svc.apply_chat_limits(db, uid_clear, "veg only under 100000")
        cart_svc.add_item(db, uid_clear, did, 1)
        res, err = confirm_svc.preview(db, uid_clear)
        assert err is None and res.get("confirmation_id"), (res, err)
        order, err = confirm_svc.place(db, uid_clear, res["confirmation_id"])
        assert err is None and order is not None
        cart = db.query(Cart).filter(Cart.user_id == uid_clear).first()
        db.refresh(cart)
        assert cart.restaurant_id is None
        assert cart.extra_allergens == []
        assert cart.stricter_diet is None
        assert cart.max_total is None
    finally:
        db.close()


def test_eval_token_rate_limit_default_100_and_configurable(monkeypatch):
    from app.config import Settings
    assert Settings.model_fields["eval_token_rate_limit"].default == 100
    auth_api._rate.clear()
    try:
        body = {"diet": "veg", "allergens": [], "city": "Nowhere", "budget": 500}
        codes = [client.post("/api/eval/token", json=body).status_code for _ in range(11)]
        assert 429 not in codes, codes
        monkeypatch.setattr(auth_api, "RATE_LIMIT", 2)
        auth_api._rate.clear()
        codes = [client.post("/api/eval/token", json=body).status_code for _ in range(3)]
        assert codes == [400, 400, 429], codes
    finally:
        auth_api._rate.clear()


def test_place_rejects_changed_price_restrictions_and_confirmed_total(make_user):
    did, price = find_dish(lambda d, r: r.is_open and d.price <= 2000)

    # price changes after preview
    uid = make_user("nonveg")
    db = SessionLocal()
    dish = db.get(Dish, did)
    try:
        cart_svc.add_item(db, uid, did, 1)
        res, err = confirm_svc.preview(db, uid)
        assert err is None and res.get("confirmation_id"), (res, err)
        dish.price = price + 1
        db.commit()
        order, err = confirm_svc.place(db, uid, res["confirmation_id"])
        assert order is None and err == "CONFIRMATION_INVALID", (order, err)
    finally:
        dish.price = price
        db.commit()
        db.close()

    # restrictions change after preview (still harmless for this dish)
    uid = make_user("nonveg")
    db = SessionLocal()
    try:
        did2, _ = find_dish(lambda d, r: r.is_open and d.price <= 2000 and "dairy" not in (d.allergens or []))
        cart_svc.add_item(db, uid, did2, 1)
        res, err = confirm_svc.preview(db, uid)
        assert err is None and res.get("confirmation_id"), (res, err)
        cart_svc.apply_chat_limits(db, uid, "no dairy")
        order, err = confirm_svc.place(db, uid, res["confirmation_id"])
        assert order is None and err == "CONFIRMATION_INVALID", (order, err)
    finally:
        db.close()

    # confirmed total must match recomputed total
    uid = make_user("nonveg")
    db = SessionLocal()
    try:
        cart_svc.add_item(db, uid, did, 1)
        res, err = confirm_svc.preview(db, uid)
        cid = res["confirmation_id"]
        conf = db.get(Confirmation, cid)
        conf.total = conf.total + 1
        db.commit()
        order, err = confirm_svc.place(db, uid, cid)
        assert order is None and err == "CONFIRMATION_INVALID", (order, err)
    finally:
        db.close()


def test_create_order_requires_valid_confirmation(make_user):
    uid = make_user("nonveg")
    db = SessionLocal()
    try:
        did, _ = find_dish(lambda d, r: r.is_open and d.price <= 2000)
        cart_svc.add_item(db, uid, did, 1)
        assert order_svc.create_order(db, uid) is None
        assert order_svc.create_order(db, uid, "not-a-confirmation") is None
        assert db.query(Order).filter(Order.user_id == uid).count() == 0
        res, err = confirm_svc.preview(db, uid)
        assert err is None and res.get("confirmation_id"), (res, err)
        order = order_svc.create_order(db, uid, res["confirmation_id"])
        assert order is not None and order.user_id == uid
    finally:
        db.close()
