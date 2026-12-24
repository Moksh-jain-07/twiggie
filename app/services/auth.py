import secrets
import hashlib
from datetime import datetime, timedelta, timezone
from argon2 import PasswordHasher
from sqlalchemy.orm import Session
from app.models import User, Profile, ApiToken, Restaurant
from sqlalchemy import func

ph = PasswordHasher()


def hash_password(pw: str) -> str:
    return ph.hash(pw)


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return ph.verify(hashed, pw)
    except Exception:
        return False


def create_token(db: Session, user_id: int, days: int = 30) -> str:
    raw = secrets.token_urlsafe(32)
    th = hashlib.sha256(raw.encode()).hexdigest()
    db.add(ApiToken(user_id=user_id, token_hash=th, expires_at=datetime.now(timezone.utc) + timedelta(days=days)))
    db.commit()
    return raw


def user_from_token(db: Session, raw: str):
    th = hashlib.sha256(raw.encode()).hexdigest()
    tok = db.query(ApiToken).filter(ApiToken.token_hash == th).first()
    if not tok:
        return None
    if tok.expires_at and tok.expires_at < datetime.now(timezone.utc).replace(tzinfo=None):
        return None
    return db.get(User, tok.user_id)
