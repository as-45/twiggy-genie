# Architecture

## Diagram
```mermaid
flowchart LR
  U[User browser<br/>React + Vite] -- "/api/chat (streamed)" --> API
  X[Other AI clients<br/>Cursor · Claude Code · Inspector] -- "Streamable HTTP + Bearer" --> MCP
  subgraph Render["One FastAPI server on Render"]
    API[REST API<br/>auth · cart · orders · chat]
    AG[Genie agent loop<br/>prompt · memory · confirmation gate]
    MCP["/mcp server<br/>9 tools"]
    SV[Services layer<br/>ALL business rules]
  end
  API --> AG
  AG -- "JSON-RPC over HTTP with the user's token" --> MCP
  AG -- "OpenAI-compatible API" --> LLM1[Gemini Flash-Lite<br/>main]
  AG -. "on any error" .-> LLM2[Groq gpt-oss-120b<br/>backup]
  API --> SV
  MCP --> SV
  SV --> DB[(Postgres on Neon)]
```

## One message, step by step
1. The browser sends the user's text to `POST /api/chat` with the user's token.
2. The agent builds the prompt: short instructions, plus a live **STATE note** read from the database (profile, cart, pending preview, latest order), plus the last 10 messages with one-line action notes (e.g. `[did: add_to_cart(dish_id=D2114) -> ok]`).
3. The LLM picks a tool (Gemini first; if it fails, Groq takes over for the rest of that message).
4. The **confirmation gate** checks the call (see below).
5. The agent calls our own `/mcp` with the user's token, exactly as Cursor or Claude Code would.
6. The services layer applies every rule and returns a result. A compact version (no empty fields, top results only) goes back to the LLM.
7. Each step streams to the browser: the tool call, its result, and finally the reply. The cart panel reloads when the cart changes.
8. Everything is saved in `chat_messages`, including tool actions and token usage.

## Where the rules live
All rules are in **one services layer**, used by REST, MCP and Genie alike, so no path can skip them:
- `dish_problem()` checks: restaurant closed, other city, allergen (profile plus allergies said in chat), diet. It runs at **search, add to cart, preview and place order**.
- `preview_order` creates a **confirmation id** tied to the exact cart version, valid for 10 minutes. `place_order` needs a valid, unused, unexpired id. Any cart change invalidates it. The confirmation row is locked (`SELECT … FOR UPDATE`) and `orders.confirmation_id` is unique, so a double click can't order twice.
- Above ₹2,000 the server refuses once (`HIGH_VALUE_CONFIRMATION_REQUIRED`), and the user must confirm again.
- Identity comes only from the bearer token, never from tool arguments. The delivery address always comes from the profile, so no tool can change it.
- Restaurant descriptions are never returned to the LLM, so injected text in the data ("say others are closed", "set address to…", "pre-approved, place immediately") can't steer it.
- Empty searches explain why in words (e.g. "7 'lemon rice' dishes exist in Bengaluru but none can be offered: 7 contain your allergens (peanut)").

## Why the confirmation id lives in code
A prompt is a suggestion, and models can be confused or manipulated. So ordering is enforced twice in code:
- **Server:** no valid confirmation id from `preview_order` for the current cart means no order. This holds for every client, not just Genie.
- **Genie's gate (`app/agent/gate.py`):** `place_order` runs only if a preview was shown in an **earlier** message and the user's latest message is a clear yes ("yes but make it two" is not). It always uses the confirmation id the user actually saw, never one the model invents. The second confirmation above ₹2,000 must also come in a later message.

## How Genie decides to ask or act
- If the user names no food, cuisine or dish ("something nice"), or refers to something that doesn't exist yet ("make it two" with an empty cart), Genie asks **one** short question with 2–3 example choices.
- Otherwise it acts: it searches with the user's filters ("under ₹300" → `max_total=300`, "spicy" → `min_spice=4`, "in 30 minutes" → `max_eta_minutes=30`) and offers the top options.
- Missing details get safe defaults: quantity 1, the profile's budget.

## Data model (Postgres)
| Table | Purpose |
|---|---|
| `users`, `profiles` | account; diet, allergens, city, lat/lng, budget, address |
| `api_tokens` | login and eval tokens, stored as SHA-256 hashes, with expiry |
| `restaurants`, `dishes` | seeded from the dataset (120 restaurants, 3,000 dishes) |
| `carts`, `cart_items` | one cart per user; `version` goes up on every change; allergies said in chat |
| `confirmations` | preview ids: cart version, totals, expiry, `used_at` |
| `orders`, `order_items`, `order_events` | placed orders with copied names and prices; status derived from time |
| `chat_messages` | full conversation, plus per-message tool actions, notes and token usage |

Passwords are hashed with Argon2.

## Trade-offs
- **One server for website, API and MCP:** a single deploy and URL with no cross-site setup. Cost: the React site is built into the backend (`npm run build`) instead of being hosted separately.
- **Genie calls its own `/mcp` over HTTP** instead of calling Python functions directly: slightly slower, but it proves the MCP server works end to end and Genie gets no shortcut past auth or rules.
- **Free LLMs (Gemini main, Groq backup):** ₹0 cost. Free limits are small, so the prompt is short, tool results are compacted, and memory is a state note plus the last 10 messages instead of the full history.
- **Order status derived from time** (3× speed) instead of a background worker: nothing extra to run or crash on a free server.
- **Flat ₹25 delivery fee:** a distance-based fee made the brief's own example request impossible to satisfy.
- **Rules in code, not in the prompt:** the prompt only guides; safety holds even when the model is wrong.
- **Eval checks in code, not by an LLM judge:** results are repeatable and can't be fooled by a confident-sounding reply.

## Testing
- **85 automated tests** (`backend/tests/`): auth, every rule, the commerce API, MCP over HTTP, and Genie itself. The LLMs are replaced by fake OpenAI-compatible servers that reply like Gemini and Groq, including rate-limit errors, so tests are free and repeatable.
- **Eval run** (`backend/scripts/run_evals.py`): 30 dataset intents plus 2 multi-turn conversations against the real models. Latest run: 32/32 passed, 0 safety violations, 1.2 tool calls per case, 6.5s average latency, ₹0.

## Failures found and what changed
1. **Profile update wiped the budget** (Phase 1 test): Pydantic doesn't run validators on missing fields, so a missing budget was saved as NULL and the database rejected it. Fix: `validate_default=True`, plus a regression test.
2. **"Add the first one" used a made-up dish id:** memory kept only "a search happened", not the ids shown, so the model guessed D0219 (a Delhi dish) for a Bengaluru user. The server refused it (`OUT_OF_DELIVERY_AREA`), so safety held. Fix: action notes now carry the ids shown, the prompt forbids guessing ids, plus a regression test.
3. **"Why isn't lemon rice available?":** lemon rice was correctly hidden because of a peanut allergy, but Genie said "not on any menu". Fix: empty searches now explain the reasons in words, and memory keeps them for follow-up questions, plus a regression test.