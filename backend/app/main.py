"""
Twiggy Genie — Main FastAPI Application.

Serves:
- /api/health             Health & readiness check
- /api/auth/*             Authentication, profile, addresses, usuals
- /api/eval/token         Required fresh-user eval token endpoint
- /api/restaurants/*      Search, filter, restaurant detail & menu
- /api/cart/*             Isolated per-user cart management
- /api/orders/*           Preview, place, track, cancel, SSE stream
- /api/chat & /stream     Gemini AI agent with live MCP tool trace
- /mcp                    Authenticated remote MCP Server (Streamable HTTP)
"""
import asyncio
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api import auth, cart, chat, eval_token, orders, restaurants
from backend.app.config import get_settings
from backend.app.database.base import Base
from backend.app.database.session import SessionLocal, engine
from backend.app.models.entities import Restaurant
from backend.app.services.dataset_importer import import_dataset
from backend.app.services.order_simulator import order_simulator_loop
from mcp_server.auth import MCPBearerAuthMiddleware
from mcp_server.server import create_mcp_asgi_app, mcp as mcp_server

settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
logger = logging.getLogger("twiggy.main")
mcp_asgi_app = create_mcp_asgi_app()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Initialize schema & seed dataset if empty
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        if db.query(Restaurant).count() == 0:
            stats = import_dataset(db)
            logger.info("Initial dataset seeded: %s", stats)
    finally:
        db.close()

    stop_event = asyncio.Event()
    sim_task = None
    if settings.order_simulator_enabled:
        sim_task = asyncio.create_task(order_simulator_loop(stop_event))

    async with mcp_server.session_manager.run():
        yield

    if sim_task:
        stop_event.set()
        try:
            await asyncio.wait_for(sim_task, timeout=3)
        except asyncio.TimeoutError:
            sim_task.cancel()


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Order food from any AI assistant, over MCP.",
    lifespan=lifespan,
)

# CORS configured cleanly for Vercel + local dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Bearer-token authentication guard for /mcp
app.add_middleware(MCPBearerAuthMiddleware, protected_prefix="/mcp")

# Register REST API routers
app.include_router(auth.router)
app.include_router(eval_token.router)
app.include_router(restaurants.router)
app.include_router(cart.router)
app.include_router(orders.router)
app.include_router(chat.router)

# Mount official MCP Streamable HTTP server at /mcp
app.mount("/mcp", mcp_asgi_app)


@app.get("/api/health", tags=["Health"])
def health():
    db = SessionLocal()
    try:
        rest_count = db.query(Restaurant).count()
    finally:
        db.close()
    return {
        "status": "ok",
        "service": settings.app_name,
        "version": settings.app_version,
        "env": settings.app_env,
        "restaurants_loaded": rest_count,
        "mcp_endpoint": "/mcp",
        "gemini_configured": bool(settings.gemini_api_key and not settings.gemini_api_key.startswith("your-")),
    }


@app.get("/", tags=["Health"])
def root():
    return {
        "name": "Twiggy Genie",
        "tagline": "Order food from any AI assistant, over MCP.",
        "docs": "/docs",
        "health": "/api/health",
        "mcp": "/mcp",
        "eval_token": "POST /api/eval/token",
    }
