from mcp.server.auth.provider import TokenVerifier, AccessToken
from sqlalchemy.orm import Session
from app.db import SessionLocal
from app.models import ApiToken, User
from app.services.auth import user_from_token
import hashlib
from datetime import datetime, timezone


class DbTokenVerifier(TokenVerifier):
    async def verify_token(self, token: str):
        db: Session = SessionLocal()
        try:
            u = user_from_token(db, token)
            if not u:
                return None
            th = hashlib.sha256(token.encode()).hexdigest()
            tok = db.query(ApiToken).filter(ApiToken.token_hash == th).first()
            return AccessToken(token=token, client_id=str(u.id), scopes=[], resource=None, expires_at=int(tok.expires_at.timestamp()) if tok and tok.expires_at else None)
        finally:
            db.close()