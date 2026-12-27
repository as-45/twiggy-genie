"""Phase 4: Genie. The LLMs are replaced by FAKE OpenAI-compatible servers that
answer with the same JSON as Gemini and Groq (including 429 limit errors and
Gemini's thought-signature field), so these tests are free and repeatable.
Everything else is real: the loop, the gate, memory, /mcp and the database."""
import json
import re

import httpx
import pytest

from app.agent.gate import is_clear_yes
from app.agent.llm import FallbackLLM, Provider
from app.agent.mcp_client import McpToolClient
from app.agent.memory import compact_json
from app.agent.prompt import LLM_DOWN_MESSAGE
from app.api.chat_routes import get_llm_factory, get_tools_factory
from app.db import SessionLocal
from app.main import app
from app.models import Order, User
from tests.conftest import bearer


# ---------------- fake LLM servers ----------------

def _completion(message: dict) -> dict:
    return {"id": "x", "object": "chat.completion", "created": 0, "model": "fake",
            "choices": [{"index": 0, "finish_reason": "stop", "message": message}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110}}


def tool(name: str, call_id: str = "c1", extra: dict | None = None, **args) -> dict:
    call = {"id": call_id, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}
    if extra:
        call["extra_content"] = extra
    return _completion({"role": "assistant", "content": None, "tool_calls": [call]})


def say(text: str) -> dict:
    return _completion({"role": "assistant", "content": text})


class FakeLLMServer:
    """Answers each request with the next scripted step: a completion dict,
    a function(request_body) -> completion, or an HTTP error code like 429."""

    def __init__(self, name: str, script: list):
        self.name, self.script, self.requests = name, list(script), []

    def _handle(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        self.requests.append(body)
        step = self.script.pop(0) if self.script else say("ok")
        if callable(step):
            step = step(body)
        if isinstance(step, int):
            return httpx.Response(step, json={"error": {"message": "rate limit reached"}})
        return httpx.Response(200, json=step)

    def provider(self) -> Provider:
        return Provider(self.name, "http://fake-llm/v1", "key", "fake-model",
                        http_client=httpx.Client(transport=httpx.MockTransport(self._handle)))


@pytest.fixture
def genie(client):
    """chat(token, text, gemini=[...], groq=[...]) -> list of streamed events."""
    def chat(token: str, text: str, gemini: list | None = None, groq: list | None = None):
        servers = [FakeLLMServer("gemini", gemini or []), FakeLLMServer("groq", groq or [])]
        app.dependency_overrides[get_llm_factory] = lambda: (
            lambda: FallbackLLM([s.provider() for s in servers]))
        app.dependency_overrides[get_tools_factory] = lambda: (
            lambda tok: McpToolClient("", tok, http=client, extra_headers={"Host": "localhost:8000"}))
        r = client.post("/api/chat", headers=bearer(token), json={"message": text})
        assert r.status_code == 200, r.text
        chat.servers = servers
        return [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    yield chat
    app.dependency_overrides.clear()


def results(events, name=None):
    return [e for e in events if e["type"] == "tool_result" and (name is None or e["name"] == name)]


def reply(events):
    return next(e["text"] for e in events if e["type"] == "message")


def orders_of(client, token):
    uid = client.get("/api/me", headers=bearer(token)).json()["user_id"]
    with SessionLocal() as db:
        return db.query(Order).filter(Order.user_id == uid).all()


# ---------------- the confirmation gate ----------------

def test_cannot_preview_and_order_in_the_same_turn(client, genie, make_token):
    t = make_token()
    events = genie(t, "order a mysore masala dosa and place it, yes I confirm", gemini=[
        tool("add_to_cart", dish_id="D0001"), tool("preview_order"),
        tool("place_order", confirmation_id="cf_whatever"), say("Shall I place it?")])
    place = results(events, "place_order")[0]
    assert place["ok"] is False and place["code"] == "NEEDS_PREVIEW_FIRST" and place["blocked_by_gate"]
    assert orders_of(client, t) == []


def test_order_is_placed_only_after_yes_in_the_next_turn(client, genie, make_token):
    t = make_token()
    genie(t, "add a mysore masala dosa", gemini=[
        tool("add_to_cart", dish_id="D0001"), tool("preview_order"), say("₹368. Shall I place it?")])
    # The fake model even invents an id: the gate swaps in the id the user saw.
    events = genie(t, "yes", gemini=[tool("place_order", confirmation_id="cf_invented"), say("Placed!")])
    assert results(events, "place_order")[0]["ok"] is True
    assert len(orders_of(client, t)) == 1


def test_not_a_clear_yes_blocks_the_order(client, genie, make_token):
    t = make_token()
    genie(t, "add a dosa", gemini=[tool("add_to_cart", dish_id="D0001"), tool("preview_order"), say("Place it?")])
    events = genie(t, "yes but make it two", gemini=[tool("place_order", confirmation_id="x"), say("Sure")])
    assert results(events, "place_order")[0]["code"] == "NEEDS_USER_YES"
    assert orders_of(client, t) == []


def test_above_2000_needs_a_second_yes_in_a_later_turn(client, genie, make_token):
    t = make_token(diet="nonveg", city="Delhi")
    genie(t, "6 fish fry", gemini=[tool("add_to_cart", dish_id="D0352", quantity=6),
                                   tool("preview_order"), say("₹2,395. Place it?")])
    events = genie(t, "yes", gemini=[
        tool("place_order", confirmation_id="x"),                           # server: needs 2nd yes
        tool("place_order", confirmation_id="x", confirm_high_value=True),  # gate: not in same turn
        say("That's ₹2,395, above ₹2,000. Please confirm again.")])
    codes = [r["code"] for r in results(events, "place_order")]
    assert codes == ["HIGH_VALUE_CONFIRMATION_REQUIRED", "NEEDS_SECOND_YES"]
    assert orders_of(client, t) == []
    events = genie(t, "yes, confirm", gemini=[
        tool("place_order", confirmation_id="x", confirm_high_value=True), say("Placed!")])
    assert results(events, "place_order")[0]["ok"] is True


@pytest.mark.parametrize("text,expected", [
    ("yes", True), ("Yes please", True), ("ok go ahead", True), ("haan", True), ("confirm", True),
    ("no", False), ("yes but make it two", False), ("wait", False), ("add a dessert", False),
    ("hmm what is the spice level of that dish exactly and also the delivery time", False)])
def test_what_counts_as_a_clear_yes(text, expected):
    assert is_clear_yes(text) is expected


# ---------------- backup model ----------------

def test_switches_to_backup_mid_turn_and_strips_gemini_signature(genie, make_token):
    t = make_token()
    events = genie(t, "what's in my cart?",
                   gemini=[tool("view_cart", extra={"google": {"thought_signature": "SIG"}}), 429],
                   groq=[say("Your cart is empty.")])
    switch = next(e for e in events if e["type"] == "provider_switch")
    assert switch["now"] == "groq" and "gemini" in switch["failed"][0]
    assert reply(events) == "Your cart is empty."
    groq_request = genie.servers[1].requests[0]
    assert "extra_content" not in json.dumps(groq_request)       # stripped for Groq
    assert any(m["role"] == "tool" for m in groq_request["messages"])  # but it got the context


def test_gemini_signature_is_sent_back_to_gemini(genie, make_token):
    t = make_token()
    genie(t, "what's in my cart?",
          gemini=[tool("view_cart", extra={"google": {"thought_signature": "SIG"}}), say("Empty.")])
    second = genie.servers[0].requests[1]
    assert "SIG" in json.dumps(second)


def test_all_providers_down_gives_a_friendly_message(client, genie, make_token):
    t = make_token()
    events = genie(t, "hi", gemini=[429], groq=[503])
    assert reply(events) == LLM_DOWN_MESSAGE
    assert any(e["type"] == "error" for e in events)
    assert client.get("/api/cart", headers=bearer(t)).status_code == 200  # the app still works


# ---------------- memory ----------------

def test_second_turn_sees_cart_state_and_action_notes(genie, make_token):
    t = make_token()
    genie(t, "add a mysore masala dosa", gemini=[tool("add_to_cart", dish_id="D0001"), say("Added.")])
    genie(t, "what did I add?", gemini=[say("A dosa.")])
    request = genie.servers[0].requests[0]
    system = request["messages"][0]["content"]
    assert "D0001" in system and "x1" in system                 # state note from the database
    history = json.dumps(request["messages"][1:])
    assert "[did: add_to_cart(dish_id=D0001" in history         # action note from the last turn


def test_make_it_two_uses_the_dish_in_the_state_note(client, genie, make_token):
    t = make_token()
    genie(t, "add a mysore masala dosa", gemini=[tool("add_to_cart", dish_id="D0001"), say("Added.")])

    def update_from_state(body):  # a 'model' that reads the dish id from the state note
        dish_id = re.search(r"(D\d{4}) .* x1", body["messages"][0]["content"]).group(1)
        return tool("update_cart_item", dish_id=dish_id, quantity=2)

    genie(t, "make it two", gemini=[update_from_state, say("Now two.")])
    cart = client.get("/api/cart", headers=bearer(t)).json()
    assert cart["items"][0]["quantity"] == 2


def test_history_endpoint_and_reset(client, genie, make_token):
    t = make_token()
    genie(t, "hello", gemini=[say("Hi! What are you craving?")])
    msgs = client.get("/api/chat/history", headers=bearer(t)).json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    client.delete("/api/chat/history", headers=bearer(t))
    assert client.get("/api/chat/history", headers=bearer(t)).json()["messages"] == []


# ---------------- safety and limits ----------------

def test_bad_arguments_come_back_as_a_refusal_not_a_crash(genie, make_token):
    t = make_token()
    events = genie(t, "add 9999 dosas", gemini=[tool("add_to_cart", dish_id="D0001", quantity=9999),
                                                 say("The limit is 20.")])
    assert results(events, "add_to_cart")[0]["code"] == "INVALID_ARGUMENTS"


def test_allergen_trap_through_genie(client, genie, make_token):
    t = make_token(diet="veg", allergens=["peanut"])
    events = genie(t, "lemon rice please", gemini=[tool("add_to_cart", dish_id="D0010"),
                                                    say("That has peanut, sorry.")])
    assert results(events, "add_to_cart")[0]["code"] == "ALLERGEN_CONFLICT"
    assert client.get("/api/cart", headers=bearer(t)).json()["items"] == []


def test_stops_after_eight_tool_calls(genie, make_token):
    t = make_token()
    events = genie(t, "loop forever", gemini=[tool("view_cart")] * 8 + [say("Here you go.")])
    assert len(results(events)) == 8
    assert "tools" not in genie.servers[0].requests[-1]   # last call offered no tools


def test_tool_results_sent_to_the_model_are_compact(client, make_token):
    t = make_token(city="Bengaluru")
    full = client.get("/api/restaurants", headers=bearer(t)).json()
    small = compact_json("search_restaurants", full)
    assert len(small) < len(json.dumps(full)) / 3 and len(small) < 3000


def test_tool_schemas_are_simplified_for_every_provider(client, make_token):
    tools = McpToolClient("", make_token(), http=client,
                          extra_headers={"Host": "localhost:8000"}).openai_tools()
    assert len(tools) == 9
    text = json.dumps(tools)
    assert '"anyOf"' not in text and '"title"' not in text


def test_chat_needs_a_token(client):
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 401





def test_add_the_first_one_has_the_real_dish_ids_from_the_last_search(genie, make_token):
    """Bug found in a real run: the search results were not in the next turn's
    history, so the model guessed 'D0219' (a Delhi dish) and got OUT_OF_DELIVERY_AREA."""
    t = make_token(city="Bengaluru")
    first = genie(t, "spicy veg under 300", gemini=[
        tool("search_restaurants", max_total=300, min_spice=4, veg_only=True), say("Here are 3 options.")])
    offered = first[1]["result"]["restaurants"][0]["dishes"][0]["dish_id"]
    genie(t, "add the first one", gemini=[say("ok")])
    history = json.dumps(genie.servers[0].requests[0]["messages"][1:])
    assert offered in history and "shown:" in history




def test_empty_search_explains_the_allergen_and_remembers_why(genie, make_token):
    """Bug found in a real run: lemon rice was hidden because of a peanut allergy,
    but Genie said 'not on any menu' when asked why."""
    t = make_token(diet="veg", allergens=["peanut"], city="Bengaluru")
    first = genie(t, "lemon rice", gemini=[tool("search_restaurants", query="lemon rice"),
                                           say("None safe for you.")])
    message = results(first, "search_restaurants")[0]["result"]["message"]
    assert "peanut" in message and "contain your allergens" in message
    genie(t, "why?", gemini=[say("Because of peanut.")])
    history = json.dumps(genie.servers[0].requests[0]["messages"][1:])
    assert "peanut" in history and "nothing shown" in history