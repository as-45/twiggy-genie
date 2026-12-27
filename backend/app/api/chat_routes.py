"""Genie's chat API.
POST /api/chat streams Server-Sent Events: one 'data: {...}' line per step,
so the website can show the tool trace live and then the reply."""
import json
import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.agent.llm import build_llm
from app.agent.loop import run_turn
from app.agent.mcp_client import McpToolClient
from app.auth import get_current_user
from app.config import settings
from app.db import SessionLocal, get_db
from app.mcp_server import bearer_token
from app.models import ChatMessage, User

log = logging.getLogger("genie")
router = APIRouter(prefix="/api/chat", tags=["chat"])


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


# Both are dependencies so tests can swap in a fake model and an in-process /mcp.
def get_llm_factory():
    return build_llm


def get_tools_factory():
    return lambda token: McpToolClient(settings.own_base_url, token)


@router.post("")
def chat(body: ChatIn, request: Request, user: User = Depends(get_current_user),
         llm_factory=Depends(get_llm_factory), tools_factory=Depends(get_tools_factory)):
    token = bearer_token(request.headers.get("authorization"))
    user_id = user.id

    def events():
        # A new session: FastAPI closes the request's session before a stream ends.
        with SessionLocal() as db, tools_factory(token) as tools:
            try:
                for event in run_turn(db, db.get(User, user_id), body.message, llm_factory(), tools):
                    yield f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"
            except Exception:
                log.exception("chat turn failed")
                yield 'data: {"type": "error", "message": "Something went wrong. Please try again."}\n\n'

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/history")
def history(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The saved conversation, so the website can show it again after a reload."""
    rows = db.scalars(select(ChatMessage).where(ChatMessage.user_id == user.id)
                      .order_by(ChatMessage.id)).all()
    return {"messages": [{"role": r.role, "content": r.content,
                          "actions": (r.tool_calls or {}).get("actions", []),
                          "at": r.created_at.isoformat()} for r in rows]}


@router.delete("/history")
def clear_history(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Start a new conversation. The cart and orders are not touched."""
    db.execute(delete(ChatMessage).where(ChatMessage.user_id == user.id))
    db.commit()
    return {"ok": True}