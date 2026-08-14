import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.db.session import init_db
from app.routes import chat, documents, escalations, health, tenants

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Lifespan — runs once at startup and once at shutdown
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: ensure all DB tables exist before the first request arrives.
    # Safe to run on every boot — create_all is a no-op when tables already exist.
    logger.info("nexusdesk: running DB init...")
    await init_db()
    logger.info("nexusdesk: DB ready. Starting server.")

    yield  # application runs here

    # Shutdown: nothing to explicitly tear down for now (connection pools
    # close themselves), but the hook is here for future cleanup.
    logger.info("nexusdesk: shutting down.")


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------

app = FastAPI(lifespan=lifespan)

app.include_router(health.router)
app.include_router(chat.router)
app.include_router(documents.router)
app.include_router(escalations.router)
app.include_router(tenants.router)


# ---------------------------------------------------------------------------
# Global exception handler — prevents raw tracebacks leaking to clients
# ---------------------------------------------------------------------------

@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "Unhandled exception on %s %s", request.method, request.url.path
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred. Please try again later."},
    )
