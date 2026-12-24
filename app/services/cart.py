from sqlalchemy.orm import Session
from app.models import Cart, CartItem, Dish, Restaurant, Profile
from app.services.eta import haversine_km


def get_cart(db: Session, user_id: int):
    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    if not cart:
        cart = Cart(user_id=user_id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


def add_item(db: Session, user_id: int, dish_id: str, quantity: int):
    dish = db.get(Dish, dish_id)
    if not dish:
        return None
    cart = get_cart(db, user_id)
    if cart.restaurant_id and cart.restaurant_id != dish.restaurant_id:
        raise ValueError("different restaurant")
    if cart.restaurant_id is None:
        cart.restaurant_id = dish.restaurant_id
        db.commit()
    item = db.query(CartItem).filter(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id).first()
    if quantity == 0:
        if item:
            db.delete(item)
            db.commit()
        remaining = db.query(CartItem).filter(CartItem.cart_id == cart.id).count()
        if remaining == 0:
            cart.restaurant_id = None
            db.commit()
        return cart
    if item:
        item.quantity = quantity
    else:
        item = CartItem(cart_id=cart.id, dish_id=dish_id, quantity=quantity)
        db.add(item)
    db.commit()
    db.refresh(cart)
    return cart


def view_cart(db: Session, user_id: int):
    cart = get_cart(db, user_id)
    items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    out = []
    total = 0
    max_prep = 0
    for ci in items:
        dish = db.get(Dish, ci.dish_id)
        out.append({"dish_id": dish.id, "name": dish.name, "price": dish.price, "quantity": ci.quantity})
        total += dish.price * ci.quantity
        if dish.prep_minutes > max_prep:
            max_prep = dish.prep_minutes
    eta = None
    if cart.restaurant_id and items:
        r = db.get(Restaurant, cart.restaurant_id)
        prof = db.query(Profile).filter(Profile.user_id == user_id).first()
        travel = 0
        if prof and prof.lat is not None:
            km = haversine_km(prof.lat, prof.lng, r.lat, r.lng)
            travel = km / 25 * 60
        eta = max_prep + travel
    return {"restaurant_id": cart.restaurant_id, "items": out, "total": total, "eta_minutes": eta}
