from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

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


# The React website, built by `npm run build` in frontend/ into app/static.
STATIC_DIR = Path(__file__).parent / "static"
WEB_PAGE = STATIC_DIR / "index.html"
(STATIC_DIR / "assets").mkdir(parents=True, exist_ok=True)
app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")


@app.get("/", include_in_schema=False)
def root():
    """The Genie website: one page that talks to the /api routes."""
    return FileResponse(WEB_PAGE)


@app.get("/app", include_in_schema=False)
def web_app():
    return FileResponse(WEB_PAGE)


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