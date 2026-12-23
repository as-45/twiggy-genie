# Decision log

| Date | Decision | Why |
|---|---|---|
| 22 Dec | FastAPI + Postgres (Neon) + React | Python suits backend and GenAI; Neon free tier doesn't expire |
| 22 Dec | Every rule lives in a services layer | The LLM only suggests; code decides, so any MCP client meets the same rules |
| 22 Dec | Use `is_open`, not opening hours | Dataset README says restaurants with is_open false must not take orders |

Date	Decision	Why
23 Dec	Profile location = city centre	Profiles give a city, not a map pin
23 Dec	Tokens stored as SHA-256 hashes, passwords as Argon2	A leaked database can't be used to log in
23 Dec	"nuts" blocks both peanut and tree_nut; unknown allergens kept	When unsure, the safe choice wins
23 Dec	orders.confirmation_id is unique	The database itself prevents double orders





Date	Decision	Why
23 Dec	Flat ₹25 delivery fee, 25 km/h × 1.3 road factor	A distance-based fee made the brief's own example impossible
23 Dec	One function, dish_problem(), for all dish rules	Search, cart, preview and place can never disagree
23 Dec	place_order locks the confirmation and cart rows	Two calls at once give exactly one order (tested)
23 Dec	Order status calculated from time since placing	No background worker; survives restarts
23 Dec	Bug found: Pydantic skipped validators on missing fields	Fixed with validate_default=True; caught by a test