from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


# it handles the signup,login,and who am i endpoints

from app.auth import LOGIN_TOKEN_TTL, create_user, get_current_user, issue_token
from app.db import get_db
from app.models import User
from app.schemas import LoginIn, MeOut, ProfileIn, SignupIn, TokenOut, me_out
from app.security import verify_password
from app.services.normalize import CITY_CENTRES

router = APIRouter(prefix="/api", tags=["auth"])


@router.post("/auth/signup", response_model=TokenOut, status_code=201)
def signup(body: SignupIn, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(409, "This email is already registered")
    user = create_user(db, body, email=email, password=body.password)
    token, expires_at = issue_token(db, user, "login", LOGIN_TOKEN_TTL)
    try:
        db.commit()
    except IntegrityError:  # two sign-ups with the same email at once
        db.rollback()
        raise HTTPException(409, "This email is already registered")
    return TokenOut(token=token, user_id=user.id, expires_at=expires_at)


@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if (user is None or not user.password_hash
            or not verify_password(user.password_hash, body.password)):
        raise HTTPException(401, "Wrong email or password")
    token, expires_at = issue_token(db, user, "login", LOGIN_TOKEN_TTL)
    db.commit()
    return TokenOut(token=token, user_id=user.id, expires_at=expires_at)


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(get_current_user)):
    return me_out(user)


@router.put("/me/profile", response_model=MeOut)
def update_profile(body: ProfileIn, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    p = user.profile
    p.city = body.city
    p.lat, p.lng = CITY_CENTRES[body.city]
    p.diet = body.diet
    p.allergens = body.allergens
    p.default_budget = body.budget
    if body.address:
        p.address = body.address
    db.commit()
    return me_out(user)