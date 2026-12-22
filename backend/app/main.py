from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.config import settings
from app.db import check_db

app = FastAPI(title="Twiggy Genie API", version="0.1.0")


@app.get("/")
def root():
    return {"name": "Twiggy Genie", "docs": "/docs", "health": "/health"}


@app.get("/health")
def health():
    """Used by you, by Render and later by the keep-alive ping.
    Returns 503 if the database is unreachable, so problems show up early."""
    try:
        db_ok = check_db()
    except Exception:
        db_ok = False

    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={
            "status": "ok" if db_ok else "degraded",
            "database": db_ok,
            "env": settings.app_env,
        },
    )