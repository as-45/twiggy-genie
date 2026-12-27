"""Genie's confirmation gate, enforced in CODE, not in the prompt.

place_order may run only if:
  1. a preview was shown to the user in an EARLIER turn (not this one), and
  2. the user's latest message is a clear yes.
Above Rs 2,000 the server refuses once (HIGH_VALUE_CONFIRMATION_REQUIRED);
confirm_high_value=true is then allowed only after a SECOND yes, in a later turn.
The server's own confirmation-id checks still run after this gate."""
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ChatMessage, User

_YES = re.compile(
    r"\b(yes|yeah|yep|yup|ya|ok|okay|sure|confirm(ed)?|go ahead|proceed|place it|"
    r"place the order|order it|do it|haan|han|haa|theek hai|thik hai|ji)\b", re.IGNORECASE)
# Words that mean "not yet" or "change something": "yes but make it two" is NOT a yes.
_NOT_YET = re.compile(
    r"\b(no|nope|nah|not|don'?t|cancel|wait|stop|change|but|instead|make|add|remove|swap|"
    r"nahi|mat|ruko)\b", re.IGNORECASE)


def is_clear_yes(text: str) -> bool:
    text = text.strip()
    return bool(_YES.search(text)) and not _NOT_YET.search(text) and len(text.split()) <= 8


@dataclass
class PriorTurns:
    """What earlier turns did, read from saved chat messages."""
    last_preview_id: str | None = None
    high_value_asked: set[str] = field(default_factory=set)


def load_prior(db: Session, user: User) -> PriorTurns:
    """Call BEFORE the current turn is saved, so 'earlier' really means earlier."""
    prior = PriorTurns()
    rows = db.scalars(select(ChatMessage).where(
        ChatMessage.user_id == user.id, ChatMessage.role == "assistant")
        .order_by(ChatMessage.id.desc()).limit(20)).all()
    for row in rows:
        for action in (row.tool_calls or {}).get("actions", []):
            if action["name"] == "place_order" and action.get("code") == "HIGH_VALUE_CONFIRMATION_REQUIRED":
                prior.high_value_asked.add(action["args"].get("confirmation_id", ""))
            if (prior.last_preview_id is None and action["name"] == "preview_order"
                    and action.get("ok")):
                prior.last_preview_id = action.get("confirmation_id")
    return prior


def check(name: str, args: dict, prior: PriorTurns, user_message: str) -> tuple[dict, dict | None]:
    """Returns (args to use, refusal). A refusal goes back to the model as the
    tool result, so it learns what to do next; nothing reaches the server."""
    if name != "place_order":
        return args, None
    if not prior.last_preview_id:
        return args, {"ok": False, "code": "NEEDS_PREVIEW_FIRST",
                      "message": "No preview has been shown to the user in an earlier message. "
                                 "Call preview_order, show the bill, and wait for their reply."}
    if not is_clear_yes(user_message):
        return args, {"ok": False, "code": "NEEDS_USER_YES",
                      "message": "The user's latest message is not a clear yes to the preview. "
                                 "Ask them to confirm before ordering."}
    # Always use the id that was actually shown to the user; never an invented one.
    args = {**args, "confirmation_id": prior.last_preview_id}
    if args.get("confirm_high_value") and prior.last_preview_id not in prior.high_value_asked:
        return args, {"ok": False, "code": "NEEDS_SECOND_YES",
                      "message": "Above ₹2,000 the user must confirm the amount a second time. "
                                 "Call place_order without confirm_high_value first."}
    return args, None