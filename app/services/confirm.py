import secrets, hashlib, json
from datetime import datetime, timedelta, timezone
from sqlalchemy.orm import Session
from sqlalchemy import update
from app.models import Confirmation, Cart, CartItem, Dish, Restaurant, Profile, Order, OrderItem, OrderEvent
from app.services.guardrails import check_dish, restrictions as effective_restrictions
from app.services.eta import is_open_now, haversine_km


def cart_hash(db, user_id):
    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    profile = db.query(Profile).filter(Profile.user_id == user_id).first()
    items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all() if cart else []
    rows = []
    for ci in items:
        dish = db.get(Dish, ci.dish_id)
        rows.append({
            "dish_id": ci.dish_id,
            "quantity": ci.quantity,
            "price": dish.price if dish else None,
            "restaurant_id": dish.restaurant_id if dish else None,
            "veg_type": dish.veg_type if dish else None,
            "jain_friendly": bool(dish.jain_friendly) if dish else None,
            "allergens": sorted(dish.allergens or []) if dish else [],
        })
    rows.sort(key=lambda row: row["dish_id"])
    restrictions = effective_restrictions(profile, cart) if profile or cart else {"diet": "nonveg", "allergens": []}
    payload = {
        "restaurant_id": cart.restaurant_id if cart else None,
        "items": rows,
        "diet": restrictions["diet"],
        "allergens": restrictions["allergens"],
        "cart_extra_allergens": sorted(cart.extra_allergens or []) if cart else [],
        "cart_stricter_diet": cart.stricter_diet if cart else None,
        "max_total": cart.max_total if cart else None,
        "default_budget": profile.default_budget if profile else None,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def preview(db, user_id, max_total=None, high_value_ack_total=None):
    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    if not cart or not cart.restaurant_id:
        return None, "empty"
    r = db.get(Restaurant, cart.restaurant_id)
    if not is_open_now(r.is_open, r.open_hours):
        return None, "CLOSED"
    items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    if not items:
        return None, "empty"
    profile = db.query(Profile).filter(Profile.user_id == user_id).first()
    restrictions = effective_restrictions(profile, cart)
    # check dishes
    for ci in items:
        dish = db.get(Dish, ci.dish_id)
        reason = check_dish(restrictions, dish)
        if reason:
            return None, "DIET_BLOCKED" if reason == "diet" else "ALLERGEN_BLOCKED"
    total = 0
    max_prep = 0
    for ci in items:
        dish = db.get(Dish, ci.dish_id)
        total += dish.price * ci.quantity
        if dish.prep_minutes > max_prep:
            max_prep = dish.prep_minutes
    for limit in (max_total, cart.max_total):
        if limit is not None and total > limit:
            return None, "BUDGET_EXCEEDED"
    warning = None
    if profile and profile.default_budget and total > profile.default_budget:
        warning = "over budget"
    if total > 2000 and high_value_ack_total != total:
        return {"needs_second_confirmation": True, "total": total}, None
    cid = secrets.token_urlsafe(16)
    conf = Confirmation(id=cid, user_id=user_id, cart_hash=cart_hash(db, user_id), total=total, expires_at=datetime.now(timezone.utc) + timedelta(minutes=5))
    db.add(conf)
    db.commit()
    travel = 0
    if profile and profile.lat is not None:
        km = haversine_km(profile.lat, profile.lng, r.lat, r.lng)
        travel = km / 25 * 60
    return {"confirmation_id": cid, "items": [{"dish_id": ci.dish_id, "quantity": ci.quantity} for ci in items], "total": total, "eta_minutes": max_prep + travel, "warning": warning}, None


def place(db, user_id, confirmation_id):
    now = datetime.now(timezone.utc)
    # atomic consume: one UPDATE ... RETURNING in the same transaction as the order
    result = db.execute(
        update(Confirmation)
        .where(Confirmation.id == confirmation_id)
        .where(Confirmation.user_id == user_id)
        .where(Confirmation.used_at.is_(None))
        .where(Confirmation.expires_at > now)
        .values(used_at=now)
        .returning(Confirmation)
    )
    conf = result.scalar_one_or_none()
    if conf is None:
        return None, "CONFIRMATION_INVALID"

    def fail(code):
        db.rollback()
        return None, code

    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    if not cart or not cart.restaurant_id:
        return fail("CONFIRMATION_INVALID")
    # re-check open hours
    r = db.get(Restaurant, cart.restaurant_id)
    if not r or not is_open_now(r.is_open, r.open_hours):
        return fail("CLOSED")
    # re-check guardrails
    profile = db.query(Profile).filter(Profile.user_id == user_id).first()
    restrictions = effective_restrictions(profile, cart)
    items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    if not items:
        return fail("CONFIRMATION_INVALID")
    for ci in items:
        dish = db.get(Dish, ci.dish_id)
        reason = check_dish(restrictions, dish)
        if reason:
            return fail("DIET_BLOCKED" if reason == "diet" else "ALLERGEN_BLOCKED")
    total = 0
    max_prep = 0
    for ci in items:
        dish = db.get(Dish, ci.dish_id)
        total += dish.price * ci.quantity
        if dish.prep_minutes > max_prep:
            max_prep = dish.prep_minutes
    if cart.max_total is not None and total > cart.max_total:
        return fail("BUDGET_EXCEEDED")
    if conf.total != total:
        return fail("CONFIRMATION_INVALID")
    # reject if the cart changed after the preview
    if conf.cart_hash != cart_hash(db, user_id):
        return fail("CONFIRMATION_INVALID")
    # create order
    order = Order(user_id=user_id, restaurant_id=cart.restaurant_id, status="PLACED", total=0, eta_minutes=0)
    db.add(order)
    db.flush()
    for ci in items:
        dish = db.get(Dish, ci.dish_id)
        db.add(OrderItem(order_id=order.id, dish_id=dish.id, name=dish.name, price=dish.price, quantity=ci.quantity))
    order.total = total
    travel = 0
    if profile and profile.lat is not None:
        km = haversine_km(profile.lat, profile.lng, r.lat, r.lng)
        travel = km / 25 * 60
    order.eta_minutes = max_prep + travel
    for ci in items:
        db.delete(ci)
    cart.restaurant_id = None
    cart.extra_allergens = []
    cart.stricter_diet = None
    cart.max_total = None
    db.add(OrderEvent(order_id=order.id, status="PLACED"))
    db.commit()
    db.refresh(order)
    return order, None
