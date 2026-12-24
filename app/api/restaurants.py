from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import func
from app.db import get_db
from app.models import Restaurant, Dish, Profile
from app.api.auth import current_user
from app.services.eta import haversine_km, is_open_now

router = APIRouter(prefix="/api")


@router.get("/restaurants")
def list_restaurants(
    cuisine: str | None = None,
    veg: bool | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta: float | None = None,
    user=Depends(current_user),
    db: Session = Depends(get_db),
):
    profile = db.query(Profile).filter(Profile.user_id == user.id).first()
    city = profile.city if profile else None
    q = db.query(Restaurant).filter(Restaurant.city == city)
    if cuisine:
        q = q.filter(Restaurant.cuisine == cuisine)
    if min_rating is not None:
        q = q.filter(Restaurant.rating >= min_rating)
    results = []
    for r in q.all():
        if not is_open_now(r.is_open, r.open_hours):
            continue
        if max_eta is not None and profile and profile.lat is not None:
            km = haversine_km(profile.lat, profile.lng, r.lat, r.lng)
            if km / 25 * 60 > max_eta:
                continue
        if veg:
            has_veg = db.query(Dish).filter(Dish.restaurant_id == r.id, Dish.veg_type == "veg").first() is not None
            if not has_veg:
                continue
        if max_price is not None:
            minp = db.query(func.min(Dish.price)).filter(Dish.restaurant_id == r.id).scalar()
            if minp is None or minp > max_price:
                continue
        results.append({
            "id": r.id,
            "name": r.name,
            "city": r.city,
            "cuisine": r.cuisine,
            "lat": r.lat,
            "lng": r.lng,
            "rating": r.rating,
            "open_hours": r.open_hours,
            "is_open": r.is_open,
            "price_band": r.price_band,
        })
    return results


@router.get("/restaurants/{rid}/menu")
def menu(rid: str, user=Depends(current_user), db: Session = Depends(get_db)):
    r = db.get(Restaurant, rid)
    if not r:
        raise HTTPException(404)
    dishes = db.query(Dish).filter(Dish.restaurant_id == rid).all()
    return [{"id": d.id, "restaurant_id": d.restaurant_id, "name": d.name, "veg_type": d.veg_type,
             "jain_friendly": d.jain_friendly, "spice_level": d.spice_level, "allergens": d.allergens,
             "price": d.price, "prep_minutes": d.prep_minutes, "rating": d.rating} for d in dishes]
