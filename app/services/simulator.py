import threading
import time
from app.config import ORDER_INTERVAL
from app.db import SessionLocal
from app.models import Order, OrderEvent

STATES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def _step():
    db = SessionLocal()
    try:
        orders = db.query(Order).filter(Order.status.in_(STATES[:-1])).all()
        for o in orders:
            idx = STATES.index(o.status)
            nxt = STATES[idx + 1]
            o.status = nxt
            db.add(OrderEvent(order_id=o.id, status=nxt))
        db.commit()
    finally:
        db.close()


def start_simulator():
    def loop():
        while True:
            time.sleep(ORDER_INTERVAL)
            try:
                _step()
            except Exception:
                pass
    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t
