from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.auth import EVAL_TOKEN_TTL, create_user, issue_token
from app.db import get_db
from app.schemas import ProfileIn

#the endpoint that hackathon testers will call first. it returns the token {"token": ...}

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token")
def eval_token(body: ProfileIn | None = None, db: Session = Depends(get_db)) -> dict:
    """Creates a FRESH test user from the profile and returns a bearer token
    for the MCP server. It never reuses or opens an existing account."""
    profile = body or ProfileIn()
    user = create_user(db, profile, is_test=True)
    token, _ = issue_token(db, user, "eval", EVAL_TOKEN_TTL)
    db.commit()
    return {"token": token}