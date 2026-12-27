from sqlalchemy.orm import Session
from app.models import Order, OrderEvent


def create_order(db: Session, user_id: int, confirmation_id: str | None = None):
    if not confirmation_id:
        return None
    from app.services import confirm as confirm_svc
    order, err = confirm_svc.place(db, user_id, confirmation_id)
    if err:
        return None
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
