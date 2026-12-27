"""Genie's tool loop for ONE user message (one turn).

  model -> tool call -> gate -> /mcp -> compact result -> model -> ... -> reply

It yields small events as it goes, so the website can stream a readable
tool trace. Everything is saved to chat_messages at the end of the turn."""
from collections.abc import Iterator

from sqlalchemy.orm import Session

from app.agent import gate, memory
from app.agent.llm import FallbackLLM, LLMUnavailable
from app.agent.mcp_client import McpToolClient
from app.agent.prompt import LLM_DOWN_MESSAGE, SYSTEM_PROMPT, TOO_MANY_STEPS_MESSAGE
from app.models import ChatMessage, User

MAX_TOOL_CALLS = 8
CART_TOOLS = {"add_to_cart", "update_cart_item", "place_order", "cancel_order"}


def run_turn(db: Session, user: User, text: str, llm: FallbackLLM,
             tools: McpToolClient) -> Iterator[dict]:
    text = (text or "").strip()[:2000]
    prior = gate.load_prior(db, user)            # BEFORE saving this turn
    history = memory.history_messages(db, user)
    db.add(ChatMessage(user_id=user.id, role="user", content=text))
    db.commit()

    messages = [{"role": "system", "content": SYSTEM_PROMPT + "\n\n" + memory.state_note(db, user)},
                *history, {"role": "user", "content": text}]
    openai_tools = tools.openai_tools()
    llm.new_turn()

    actions: list[dict] = []
    notes: list[str] = []
    providers: list[str] = []
    usage = {"llm_calls": 0, "input_tokens": 0, "output_tokens": 0, "llm_ms": 0}
    reply_text = ""
    try:
        while True:
            out_of_steps = len(actions) >= MAX_TOOL_CALLS
            try:
                # When out of steps, offer no tools: the model must answer in words.
                reply = llm.complete(messages, None if out_of_steps else openai_tools)
            except LLMUnavailable as e:
                yield {"type": "error", "message": f"All AI providers failed: {e}"}
                reply_text = LLM_DOWN_MESSAGE
                break
            usage["llm_calls"] += 1
            usage["input_tokens"] += reply.input_tokens
            usage["output_tokens"] += reply.output_tokens
            usage["llm_ms"] += reply.latency_ms
            if reply.provider not in providers:
                providers.append(reply.provider)
            if reply.fell_back_from:
                yield {"type": "provider_switch", "failed": reply.fell_back_from, "now": reply.provider}

            messages.append(reply.assistant_message)
            if not reply.tool_calls:
                reply_text = reply.text.strip() or (TOO_MANY_STEPS_MESSAGE if out_of_steps else "Done.")
                break

            for call in reply.tool_calls:
                yield {"type": "tool_call", "name": call.name, "arguments": call.arguments,
                       "provider": reply.provider}
                args, refusal = gate.check(call.name, call.arguments, prior, text)
                result = refusal or tools.call_tool(call.name, args)
                action = {"name": call.name, "args": args, "ok": bool(result.get("ok")),
                          "code": result.get("code"), "provider": reply.provider,
                          "blocked_by_gate": refusal is not None}
                if call.name == "preview_order" and result.get("ok"):
                    action["confirmation_id"] = result.get("confirmation_id")
                actions.append(action)
                notes.append(memory.action_note(call.name, args, result))
                yield {"type": "tool_result", "name": call.name, "ok": action["ok"],
                       "code": action["code"], "message": result.get("message"),
                       "blocked_by_gate": action["blocked_by_gate"],
                       "cart_changed": call.name in CART_TOOLS and action["ok"],
                       "result": memory.compact(call.name, result)}
                messages.append({"role": "tool", "tool_call_id": call.id,
                                 "content": memory.compact_json(call.name, result)})
    finally:
        # Saved even if something above failed, so the next turn's gate and
        # memory see exactly what happened.
        db.add(ChatMessage(user_id=user.id, role="assistant", content=reply_text or "(no reply)",
                           tool_calls={"actions": actions, "notes": notes,
                                       "providers": providers, "usage": usage}))
        db.commit()

    yield {"type": "message", "text": reply_text}
    yield {"type": "done", "tool_calls": len(actions), "providers": providers, "usage": usage}