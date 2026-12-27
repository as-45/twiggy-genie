from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app import models  # noqa: F401  (importing registers the tables)
from app.api import auth_routes, chat_routes, commerce_routes, eval_routes
from app.config import settings
from app.db import Base, check_db, engine
from app.mcp_server import mcp, mcp_http_app
from app.services.errors import ServiceError, http_status


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Creates any missing tables. It does not change existing ones.
    Base.metadata.create_all(bind=engine)
    # The MCP app is mounted inside FastAPI, so its own startup never runs:
    # we start its session manager here, for as long as the server is up.
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="Twiggy Genie API", version="0.5.0", lifespan=lifespan)
app.include_router(auth_routes.router)
app.include_router(eval_routes.router)
app.include_router(commerce_routes.router)
app.include_router(chat_routes.router)


@app.exception_handler(ServiceError)
async def service_error_handler(request: Request, exc: ServiceError):
    """A rule refusal becomes a clear JSON answer, never a crash."""
    return JSONResponse(status_code=http_status(exc.code), content=exc.to_dict())


@app.get("/")
def root():
    return {"name": "Twiggy Genie", "docs": "/docs", "health": "/health", "mcp": "/mcp"}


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


# MUST stay last: a mount at "/" catches every path the routes above don't.
# The MCP app itself only answers /mcp, so the endpoint is exactly /mcp.
app.mount("/", mcp_http_app)