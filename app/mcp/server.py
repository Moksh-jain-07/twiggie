from pydantic import BaseModel
from mcp.server import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.server.auth.middleware.auth_context import get_access_token
from sqlalchemy.orm import Session
from app.db import SessionLocal
from app.config import ALLOWED_HOSTS
from app.models import User, Profile, Restaurant, Dish
from app.services import cart as cart_svc, orders as order_svc, confirm as confirm_svc
from app.services.guardrails import check_dish
from app.services.eta import is_open_now, haversine_km


class RestaurantOut(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: str


class DishOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: str
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float


class CartItemOut(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int


class CartOut(BaseModel):
    restaurant_id: str | None
    items: list[CartItemOut]
    total: int
    eta_minutes: float | None


class PreviewOut(BaseModel):
    confirmation_id: str | None = None
    items: list[dict] | None = None
    total: int | None = None
    eta_minutes: float | None = None
    warning: str | None = None
    needs_second_confirmation: bool | None = None
    error: str | None = None


class OrderOut(BaseModel):
    id: int
    status: str
    total: int
    eta_minutes: float


def _db() -> Session:
    return SessionLocal()


def _user_id() -> int:
    at = get_access_token()
    if not at:
        raise ValueError("unauthorized")
    return int(at.client_id)


def _restrictions(db, user_id, diet=None, exclude=None):
    profile = db.query(Profile).filter(Profile.user_id == user_id).first()
    restrictions = {"diet": profile.diet if profile else "nonveg", "allergens": list(profile.allergens or []) if profile else []}
    if diet:
        # only stricter: jain > veg, eggetarian? keep simple: replace if provided
        restrictions["diet"] = diet
    if exclude:
        restrictions["allergens"] = list(set(restrictions["allergens"] + exclude))
    return restrictions, profile


from mcp.server.auth.settings import AuthSettings
from app.mcp.auth import DbTokenVerifier

mcp = MCPServer(name="twiggy", token_verifier=DbTokenVerifier(), auth=AuthSettings(issuer_url="http://localhost", resource_server_url="http://localhost"))


@mcp.tool()
def search_restaurants(query: str | None = None, cuisine: str | None = None, diet: str | None = None,
                      exclude_allergens: list[str] | None = None, max_price: int | None = None,
                      min_rating: float | None = None, max_eta: float | None = None, spice: str | None = None):
    db = _db()
    try:
        uid = _user_id()
        profile = db.query(Profile).filter(Profile.user_id == uid).first()
        city = profile.city if profile else None
        q = db.query(Restaurant).filter(Restaurant.city == city)
        if cuisine:
            q = q.filter(Restaurant.cuisine == cuisine)
        if min_rating is not None:
            q = q.filter(Restaurant.rating >= min_rating)
        restrictions, _ = _restrictions(db, uid, diet, exclude_allergens)
        out = []
        for r in q.all():
            if not is_open_now(r.is_open, r.open_hours):
                continue
            if max_eta is not None and profile and profile.lat is not None:
                if haversine_km(profile.lat, profile.lng, r.lat, r.lng) / 25 * 60 > max_eta:
                    continue
            dishes = db.query(Dish).filter(Dish.restaurant_id == r.id).all()
            if max_price is not None:
                prices = [d.price for d in dishes]
                if not prices or min(prices) > max_price:
                    continue
            # filter blocked dishes
            allowed = []
            for d in dishes:
                if spice and d.spice_level != spice:
                    continue
                if check_dish(restrictions, d) is None:
                    allowed.append(d)
            if not allowed:
                continue
            if query and query.lower() not in r.name.lower():
                # still include? require match in name or dish
                if not any(query.lower() in d.name.lower() for d in allowed):
                    continue
            out.append(RestaurantOut(id=r.id, name=r.name, city=r.city, cuisine=r.cuisine, lat=r.lat, lng=r.lng, rating=r.rating, open_hours=r.open_hours, is_open=r.is_open, price_band=r.price_band).model_dump())
            if len(out) >= 5:
                break
        return out
    finally:
        db.close()


@mcp.tool()
def get_menu(restaurant_id: str):
    db = _db()
    try:
        dishes = db.query(Dish).filter(Dish.restaurant_id == restaurant_id).all()
        return [DishOut(id=d.id, restaurant_id=d.restaurant_id, name=d.name, veg_type=d.veg_type, jain_friendly=d.jain_friendly, spice_level=d.spice_level, allergens=d.allergens or [], price=d.price, prep_minutes=d.prep_minutes, rating=d.rating).model_dump() for d in dishes]
    finally:
        db.close()


@mcp.tool()
def add_to_cart(dish_id: str, quantity: int, exclude_allergens: list[str] | None = None, diet: str | None = None):
    db = _db()
    try:
        uid = _user_id()
        dish = db.get(Dish, dish_id)
        if not dish:
            return {"error": "NOT_FOUND"}
        r = db.get(Restaurant, dish.restaurant_id)
        if not is_open_now(r.is_open, r.open_hours):
            return {"error": "CLOSED"}
        restrictions, profile = _restrictions(db, uid, diet, exclude_allergens)
        reason = check_dish(restrictions, dish)
        if reason == "diet":
            return {"error": "DIET_BLOCKED"}
        if reason == "allergen":
            return {"error": "ALLERGEN_BLOCKED"}
        try:
            cart_svc.add_item(db, uid, dish_id, quantity)
        except ValueError:
            return {"error": "DIFFERENT_RESTAURANT"}
        return cart_svc.view_cart(db, uid)
    finally:
        db.close()


@mcp.tool()
def view_cart():
    db = _db()
    try:
        uid = _user_id()
        return cart_svc.view_cart(db, uid)
    finally:
        db.close()


@mcp.tool()
def preview_order(max_total: int | None = None, high_value_ack_total: int | None = None):
    db = _db()
    try:
        uid = _user_id()
        res, err = confirm_svc.preview(db, uid, max_total, high_value_ack_total)
        if err:
            return {"error": err}
        return res
    finally:
        db.close()


@mcp.tool()
def place_order(confirmation_id: str):
    db = _db()
    try:
        uid = _user_id()
        o, err = confirm_svc.place(db, uid, confirmation_id)
        if err:
            return {"error": err}
        if o is None:
            return {"error": "CONFIRMATION_INVALID"}
        return {"id": o.id, "status": o.status, "total": o.total, "eta_minutes": o.eta_minutes}
    finally:
        db.close()


@mcp.tool()
def track_order(order_id: int):
    db = _db()
    try:
        uid = _user_id()
        res = order_svc.track(db, uid, order_id)
        if res is None:
            return {"error": "NOT_FOUND"}
        o, events = res
        return {"id": o.id, "status": o.status, "total": o.total, "eta_minutes": o.eta_minutes, "events": [{"status": e.status, "created_at": str(e.created_at)} for e in events]}
    finally:
        db.close()


@mcp.tool()
def cancel_order(order_id: int):
    db = _db()
    try:
        uid = _user_id()
        try:
            o = order_svc.cancel(db, uid, order_id)
        except ValueError:
            return {"error": "CANNOT_CANCEL"}
        if o is None:
            return {"error": "NOT_FOUND"}
        return {"id": o.id, "status": o.status}
    finally:
        db.close()


def create_mcp_app():
    from app.config import ALLOWED_HOSTS
    tss = TransportSecuritySettings(allowed_hosts=ALLOWED_HOSTS)
    return mcp.streamable_http_app(stateless_http=True, transport_security=tss)