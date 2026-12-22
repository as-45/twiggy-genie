# Decision log

| Date | Decision | Why |
|---|---|---|
| 22 Dec | FastAPI + Postgres (Neon) + React | Python suits backend and GenAI; Neon free tier doesn't expire |
| 22 Dec | Every rule lives in a services layer | The LLM only suggests; code decides, so any MCP client meets the same rules |
| 22 Dec | Use `is_open`, not opening hours | Dataset README says restaurants with is_open false must not take orders |