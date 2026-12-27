from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
import asyncio, json
from app.db import get_db
from app.api.auth import current_user
from app.services import cart as cart_svc
from app.services import orders as order_svc

router = APIRouter(prefix="/api")


class AddItemIn(BaseModel):
    dish_id: str
    quantity: int


@router.post("/cart/items")
def add_item(body: AddItemIn, user=Depends(current_user), db: Session = Depends(get_db)):
    try:
        cart = cart_svc.add_item(db, user.id, body.dish_id, body.quantity)
    except ValueError as e:
        detail = str(e)
        if detail not in ("DIFFERENT_RESTAURANT", "DIET_BLOCKED", "ALLERGEN_BLOCKED",
                          "INVALID_QUANTITY", "BUDGET_EXCEEDED"):
            detail = "INVALID_REQUEST"
        raise HTTPException(400, detail)
    if cart is None:
        raise HTTPException(404, "dish not found")
    return cart_svc.view_cart(db, user.id)


@router.get("/cart")
def get_cart(user=Depends(current_user), db: Session = Depends(get_db)):
    return cart_svc.view_cart(db, user.id)


class PreviewIn(BaseModel):
    max_total: int | None = None
    high_value_ack_total: int | None = None

class PlaceIn(BaseModel):
    confirmation_id: str


@router.post("/orders/preview")
def preview(body: PreviewIn, user=Depends(current_user), db: Session = Depends(get_db)):
    from app.services import confirm as confirm_svc
    res, err = confirm_svc.preview(db, user.id, body.max_total, body.high_value_ack_total)
    if err:
        raise HTTPException(400, err)
    return res


@router.post("/orders/place")
def place(body: PlaceIn, user=Depends(current_user), db: Session = Depends(get_db)):
    from app.services import confirm as confirm_svc
    o, err = confirm_svc.place(db, user.id, body.confirmation_id)
    if err:
        raise HTTPException(400, err)
    if o is None:
        raise HTTPException(400, "invalid")
    return {"id": o.id, "status": o.status, "total": o.total, "eta_minutes": o.eta_minutes}


@router.get("/orders/{oid}")
def track(oid: int, user=Depends(current_user), db: Session = Depends(get_db)):
    res = order_svc.track(db, user.id, oid)
    if res is None:
        raise HTTPException(404)
    o, events = res
    return {"id": o.id, "status": o.status, "total": o.total, "eta_minutes": o.eta_minutes, "events": [{"status": e.status, "created_at": e.created_at} for e in events]}


@router.post("/orders/{oid}/cancel")
def cancel(oid: int, user=Depends(current_user), db: Session = Depends(get_db)):
    try:
        o = order_svc.cancel(db, user.id, oid)
    except ValueError:
        raise HTTPException(400, "cannot cancel")
    if o is None:
        raise HTTPException(404)
    return {"id": o.id, "status": o.status}


@router.get("/orders/{oid}/stream")
async def order_stream(oid: int, user=Depends(current_user), db: Session = Depends(get_db)):
    async def gen():
        last = 0
        while True:
            res = order_svc.track(db, user.id, oid)
            if res is None:
                yield "event: error\ndata: {\"error\": \"order not found\"}\n\n"
                return
            o, events = res
            for e in events:
                if e.id > last:
                    last = e.id
                    payload = {"id": o.id, "status": e.status, "created_at": str(e.created_at), "total": o.total, "eta_minutes": o.eta_minutes}
                    yield f"event: status\ndata: {json.dumps(payload)}\n\n"
            if o.status in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(2)
    headers = {"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"}
    return StreamingResponse(gen(), media_type="text/event-stream", headers=headers)
