from sqlalchemy.orm import Session
from app.models import Order, OrderItem, Cart, CartItem, Dish, Restaurant, OrderEvent
from app.services.eta import is_open_now


def create_order(db: Session, user_id: int):
    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    if not cart or not cart.restaurant_id:
        return None
    r = db.get(Restaurant, cart.restaurant_id)
    if not is_open_now(r.is_open, r.open_hours):
        raise ValueError("closed")
    items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    if not items:
        return None
    total = 0
    max_prep = 0
    order = Order(user_id=user_id, restaurant_id=cart.restaurant_id, status="PLACED", total=0, eta_minutes=0)
    db.add(order)
    db.commit()
    db.refresh(order)
    for ci in items:
        dish = db.get(Dish, ci.dish_id)
        db.add(OrderItem(order_id=order.id, dish_id=dish.id, name=dish.name, price=dish.price, quantity=ci.quantity))
        total += dish.price * ci.quantity
        if dish.prep_minutes > max_prep:
            max_prep = dish.prep_minutes
    order.total = total
    # eta travel
    from app.models import Profile
    from app.services.eta import haversine_km
    prof = db.query(Profile).filter(Profile.user_id == user_id).first()
    travel = 0
    if prof and prof.lat is not None:
        km = haversine_km(prof.lat, prof.lng, r.lat, r.lng)
        travel = km / 25 * 60
    order.eta_minutes = max_prep + travel
    # clear cart
    for ci in items:
        db.delete(ci)
    cart.restaurant_id = None
    db.commit()
    db.refresh(order)
    # log event
    from app.models import OrderEvent
    db.add(OrderEvent(order_id=order.id, status="PLACED"))
    db.commit()
    return order


def track(db: Session, user_id: int, order_id: int):
    o = db.query(Order).filter(Order.id == order_id, Order.user_id == user_id).first()
    if not o:
        return None
    events = db.query(OrderEvent).filter(OrderEvent.order_id == order_id).all()
    return o, events


def cancel(db: Session, user_id: int, order_id: int):
    o = db.query(Order).filter(Order.id == order_id, Order.user_id == user_id).first()
    if not o:
        return None
    if o.status not in ("PLACED", "ACCEPTED"):
        raise ValueError("cannot cancel")
    o.status = "CANCELLED"
    from app.models import OrderEvent
    db.add(OrderEvent(order_id=o.id, status="CANCELLED"))
    db.commit()
    return o
