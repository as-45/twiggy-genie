from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import ApiToken, Cart, Profile, User
from app.schemas import ProfileIn
from app.security import hash_password, hash_token, new_token
from app.services.normalize import CITY_CENTRES

LOGIN_TOKEN_TTL = timedelta(days=7)
EVAL_TOKEN_TTL = timedelta(days=60)  # graders may test until 31 Jan


def create_user(db: Session, profile: ProfileIn, *, email: str | None = None,
                password: str | None = None, is_test: bool = False) -> User:
    user = User(
        email=email,
        password_hash=hash_password(password) if password else None,
        is_test=is_test,
    )
    db.add(user)
    db.flush()  # gets user.id from the database

    lat, lng = CITY_CENTRES[profile.city]
    db.add(Profile(
        user_id=user.id,
        address=profile.address or f"City centre, {profile.city}",
        city=profile.city, lat=lat, lng=lng,
        diet=profile.diet, allergens=profile.allergens,
        default_budget=profile.budget,
    ))
    db.add(Cart(user_id=user.id, extra_allergens=[], version=0))
    db.flush()
    return user


def issue_token(db: Session, user: User, kind: str, ttl: timedelta) -> tuple[str, datetime]:
    """Returns the real token ONCE. Only its hash is saved."""
    token = new_token()
    expires_at = datetime.now(timezone.utc) + ttl
    db.add(ApiToken(token_hash=hash_token(token), user_id=user.id,
                    kind=kind, expires_at=expires_at))
    return token, expires_at


def user_from_token(db: Session, token: str | None) -> User | None:
    """The single token check used by REST and MCP. None = reject."""
    if not token or not token.strip():
        return None
    row = db.scalar(select(ApiToken).where(ApiToken.token_hash == hash_token(token.strip())))
    if row is None or row.revoked_at is not None:
        return None
    if row.expires_at <= datetime.now(timezone.utc):
        return None
    return db.get(User, row.user_id)


_bearer = HTTPBearer(auto_error=False)


def get_current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer),
                     db: Session = Depends(get_db)) -> User:
    """Add this to any route that needs a logged-in user."""
    user = user_from_token(db, creds.credentials if creds else None)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Missing, invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user