from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session
from collections import defaultdict, deque
import time
from app.db import get_db
from app.config import EVAL_TOKEN_RATE_LIMIT, EVAL_TOKEN_RATE_WINDOW
from app.models import User, Profile, Restaurant
from app.services.auth import hash_password, verify_password, create_token, user_from_token

router = APIRouter(prefix="/api")


class SignupIn(BaseModel):
    email: str
    password: str


class LoginIn(BaseModel):
    email: str
    password: str


class ProfileIn(BaseModel):
    address: str | None = None
    lat: float | None = None
    lng: float | None = None
    city: str | None = None
    diet: str | None = None
    allergens: list[str] | None = None
    default_budget: int | None = None


def current_user(request: Request, db: Session = Depends(get_db)):
    auth = request.headers.get("authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(401)
    raw = auth.split(" ", 1)[1]
    u = user_from_token(db, raw)
    if not u:
        raise HTTPException(401)
    return u


@router.post("/signup")
def signup(body: SignupIn, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == body.email).first():
        raise HTTPException(400, "exists")
    u = User(email=body.email, password_hash=hash_password(body.password))
    db.add(u)
    db.commit()
    db.refresh(u)
    db.add(Profile(user_id=u.id))
    db.commit()
    token = create_token(db, u.id)
    return {"token": token}


@router.post("/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    u = db.query(User).filter(User.email == body.email).first()
    if not u or not u.password_hash or not verify_password(body.password, u.password_hash):
        raise HTTPException(401)
    token = create_token(db, u.id)
    return {"token": token}


@router.get("/profile")
def get_profile(user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.query(Profile).filter(Profile.user_id == user.id).first()
    return p


@router.put("/profile")
def update_profile(body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = db.query(Profile).filter(Profile.user_id == user.id).first()
    data = body.model_dump(exclude_none=True)
    city = data.get("city")
    if city and (city != p.city or p.lat is None):
        rows = db.query(Restaurant).filter(Restaurant.city == city).all()
        if not rows:
            raise HTTPException(400, "unknown city")
        data["lat"] = sum(r.lat for r in rows) / len(rows)
        data["lng"] = sum(r.lng for r in rows) / len(rows)
    for k, v in data.items():
        setattr(p, k, v)
    db.commit()
    db.refresh(p)
    return p


_rate = defaultdict(deque)
RATE_LIMIT = EVAL_TOKEN_RATE_LIMIT
RATE_WINDOW = EVAL_TOKEN_RATE_WINDOW


def _check_rate(ip: str):
    now = time.time()
    q = _rate[ip]
    while q and now - q[0] > RATE_WINDOW:
        q.popleft()
    if len(q) >= RATE_LIMIT:
        raise HTTPException(429, "rate limited")
    q.append(now)


class EvalTokenIn(BaseModel):
    diet: str
    allergens: list[str] = []
    city: str
    budget: int


@router.post("/eval/token")
def eval_token(body: EvalTokenIn, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    _check_rate(ip)
    cities = [r[0] for r in db.query(Restaurant.city).distinct().all()]
    if body.city not in cities:
        raise HTTPException(400, "unknown city")
    if body.diet not in ("veg", "jain", "eggetarian", "nonveg"):
        raise HTTPException(400, "bad diet")
    rows = db.query(Restaurant).filter(Restaurant.city == body.city).all()
    lat = sum(r.lat for r in rows) / len(rows)
    lng = sum(r.lng for r in rows) / len(rows)
    u = User()
    db.add(u)
    db.commit()
    db.refresh(u)
    p = Profile(user_id=u.id, address=body.city, lat=lat, lng=lng, city=body.city, diet=body.diet, allergens=body.allergens, default_budget=body.budget)
    db.add(p)
    db.commit()
    token = create_token(db, u.id)
    return {"token": token}
