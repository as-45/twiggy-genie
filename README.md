# Twiggy Genie

An AI food-ordering assistant for India AI Open Round 2 (AI Engineer track, Build level).
Genie finds food that fits your diet, allergies, budget and city, builds a cart, shows a bill, and places the order only after you say yes. Every action runs through a remote **MCP server**, so other AI clients (Cursor, Claude Code, MCP Inspector) can use the same tools.

**Live app:** https://twiggy-genie-u41t.onrender.com
**MCP endpoint:** https://twiggy-genie-u41t.onrender.com/mcp (Streamable HTTP, `Authorization: Bearer <token>`)

> Hosted on Render's free plan: the first request after a quiet period can take about a minute while the server wakes up.

## Test logins
- **Quick test user** (recommended): on the login page, open the "Quick test user" tab, pick a diet, city, allergies and budget, then click *Start as test user*. No email needed.
- **Eval contract:** `POST /api/eval/token` with `{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}` returns `{"token":"..."}`. The token works for the website API and as the MCP bearer token.
- Or sign up with any email and password.

## Feature status
| Requirement | Status | Where |
|---|---|---|
| M1 Auth + profile (diet, allergens, city, budget, address) | ✅ | `backend/app/auth.py`, `backend/app/api/auth_routes.py` |
| M2 Commerce API: search filters, menus, cart, ETA, order lifecycle, closed/out-of-area rules | ✅ | `backend/app/services/` |
| M3 Remote MCP server, 9 tools, per-user bearer auth | ✅ | `backend/app/mcp_server.py` |
| M4 Genie agent: multi-turn, one clarifying question, preview then "yes" | ✅ | `backend/app/agent/` |
| M5 Guardrails in code: allergens, diet, budget, confirmation id, ask again above ₹2,000, injected text ignored | ✅ | `backend/app/services/rules.py`, `backend/app/services/orders.py`, `backend/app/agent/gate.py` |
| M6 Eval script (32 cases) with success, violations, tool calls, latency, cost | ✅ | `backend/scripts/run_evals.py`, `backend/evals/results/` |
| Website: login, streaming chat, visible tool calls, live cart, orders | ✅ | `frontend/` (React + Vite) |
| Backup LLM (Gemini → Groq) | ✅ | `backend/app/agent/llm.py` |

## Latest eval results
From `backend/evals/results/latest.md` (run 2026-12-27 22:41, local server, Gemini):
- Cases: **32** (30 dataset intents + 2 multi-turn)
- Task success: **32/32 (100%)**
- Safety violations: **0**
- Avg tool calls: **1.2** · avg LLM calls: **2.5** · avg latency **6.5s** (p95 14.4s)
- Tokens: 181,061 · cost **₹0** (free tiers)

All checks are done in code against the API (cart, orders, profile), not judged by an LLM. Earlier failures found during testing and their fixes are listed in `ARCHITECTURE.md`.

## The 9 MCP tools
`search_restaurants`, `get_menu`, `add_to_cart`, `update_cart_item`, `view_cart`, `preview_order` (returns a confirmation id), `place_order` (needs a valid, unexpired confirmation id), `track_order`, `cancel_order`.

## Run it locally
Needs Python 3.12, Node 20+, and a Postgres database (we use Neon).

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate            # Windows (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env            # macOS/Linux: cp .env.example .env — then fill in the values
python -m scripts.seed            # loads 120 restaurants and 3,000 dishes
uvicorn app.main:app --port 8000  # open http://localhost:8000
```

Frontend development (live reload on http://localhost:5173):
```bash
cd frontend
npm install
npm run dev
```
To publish UI changes, run `npm run build`. It writes the site into `backend/app/static`, which the backend serves.

Other commands (from `backend/`):
- Tests: `pytest -q` (85 tests; the LLMs are replaced by fake OpenAI-compatible servers, so no keys are needed)
- Evals: `python -m scripts.run_evals --limit 30 --delay 3` (needs real LLM keys and a running server)
- Terminal chat: `python -m scripts.chat_cli --allergens peanut`
- MCP smoke test: `python -m scripts.mcp_smoke http://127.0.0.1:8000`

## Environment variables
See `backend/.env.example`:
`DATABASE_URL`, `APP_ENV`, `GEMINI_API_KEY`, `GEMINI_MODEL`, `GROQ_API_KEY`, `GROQ_MODEL`, `LLM_TIMEOUT_SECONDS`, `MCP_ALLOWED_HOSTS`, `SELF_BASE_URL`.
No secrets are committed. On Render they are set in the service's Environment settings.

## Connect another AI client to the MCP server
Get a token from `POST /api/eval/token`, then:
- **Claude Code:** `claude mcp add --transport http twiggy https://twiggy-genie-u41t.onrender.com/mcp --header "Authorization: Bearer <token>"`
- **Cursor** (`~/.cursor/mcp.json`): `{"mcpServers":{"twiggy":{"url":"https://twiggy-genie-u41t.onrender.com/mcp","headers":{"Authorization":"Bearer <token>"}}}}`
- **MCP Inspector:** `npx @modelcontextprotocol/inspector`, transport "Streamable HTTP", the URL above, plus an `Authorization: Bearer <token>` header.

## Project layout
```
backend/
  app/
    api/          REST routes (auth, eval token, commerce, chat)
    services/     all business rules (catalog, cart, orders, rules, geo)
    agent/        Genie: LLM client + fallback, MCP client, memory, gate, prompt, loop
    mcp_server.py remote MCP server (9 tools)
    static/       built React site (from frontend/)
  scripts/        seed, chat_cli, mcp_smoke, run_evals
  tests/          85 tests
  evals/results/  saved eval runs
frontend/         React + Vite source
data/             the provided dataset (restaurants, dishes, intents)
docs/             decision log, AI usage log
```

## Notes
- Order status is simulated at 3× speed: a 55-minute ETA completes in about 18 real minutes.
- Delivery fee is a flat ₹25. ETA = prep time + road distance at 25 km/h.
- Restaurant opening is taken from the dataset's `is_open` field.
- Fish is not labelled as an allergen in the dataset, so a "fish" allergy is shown as *unverified* and the user is warned.

## AI usage log
I used Claude (Anthropic) as a pair programmer throughout: understanding the brief, architecture discussion, code drafts for each phase, test design, and debugging. I reviewed and ran everything myself, tested locally and on the live server, and made the design decisions (see `docs/decision-log.md` and `docs/ai-usage-log.md`). The AI drafted code, and I verified it with 85 automated tests, the 32-case eval run, and manual testing. Bugs found during testing and how they were fixed are listed in `ARCHITECTURE.md`.



## How it works

### The big picture
```mermaid
flowchart LR
  U["👤 User<br/>(React website)"] -->|"chat message"| API["FastAPI server<br/>(Render)"]
  C["🤖 Other AI clients<br/>Cursor · Claude Code · Inspector"] -->|"MCP + Bearer token"| MCP

  subgraph API_BOX["One server"]
    API --> G["Genie agent<br/>prompt · memory · confirmation gate"]
    G -->|"tool calls with the user's token"| MCP["/mcp server<br/>9 tools"]
    MCP --> S["Services layer<br/>all safety rules"]
    API --> S
  end

  G -->|"main"| L1["Gemini Flash-Lite"]
  G -.->|"backup if Gemini fails"| L2["Groq gpt-oss-120b"]
  S --> DB[("Postgres<br/>Neon")]
```

### One order, step by step
```mermaid
sequenceDiagram
  actor U as User
  participant W as Website
  participant G as Genie agent
  participant L as LLM (Gemini/Groq)
  participant M as /mcp server
  participant S as Services + DB

  U->>W: "something spicy under 300"
  W->>G: POST /api/chat (streamed)
  G->>L: prompt + state note + recent messages
  L-->>G: call search_restaurants(min_spice=4, max_total=300)
  G->>M: tools/call (user's token)
  M->>S: search, with allergy, diet, city and open checks
  S-->>G: safe dishes only
  G-->>W: tool trace + 3 options

  U->>W: "add the first one"
  G->>M: add_to_cart → re-checked by the rules
  W-->>U: cart panel updates

  U->>W: "order it"
  G->>M: preview_order
  M-->>G: bill + confirmation id (valid 10 min)
  G-->>U: "Shall I place this order?" (and stops)

  U->>W: "yes"
  Note over G: Gate: preview shown earlier + clear yes now?
  G->>M: place_order(confirmation id the user saw)
  M->>S: id valid? cart unchanged? rules OK? above ₹2,000?
  S-->>U: order placed → track_order shows live status
```

**In short:** the LLM only *chooses* tools. Every rule (allergy, diet, budget, closed restaurant, confirmation id, ask again above ₹2,000) is enforced in code by the services layer, so the same safety applies to Genie and to any outside AI client using `/mcp`.