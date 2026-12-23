from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app import models  # noqa: F401  (importing registers the tables)
from app.api import auth_routes, eval_routes
from app.config import settings
from app.db import Base, check_db, engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Creates any missing tables. It does not change existing ones.
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Twiggy Genie API", version="0.2.0", lifespan=lifespan)
app.include_router(auth_routes.router)
app.include_router(eval_routes.router)


@app.get("/")
def root():
    return {"name": "Twiggy Genie", "docs": "/docs", "health": "/health"}


@app.get("/health")
def health():
    try:
        db_ok = check_db()
    except Exception:
        db_ok = False
    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={"status": "ok" if db_ok else "degraded", "database": db_ok,
                 "env": settings.app_env},
    )