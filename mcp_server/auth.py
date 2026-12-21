"""MCP Authentication & Bearer Token Context."""
from contextvars import ContextVar
from typing import Optional

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend.app.security.auth import decode_access_token

# Request-scoped bearer token extracted from Authorization header
current_bearer_token: ContextVar[Optional[str]] = ContextVar("current_bearer_token", default=None)
current_user_id: ContextVar[Optional[str]] = ContextVar("current_user_id", default=None)


def extract_bearer_token(header_value: Optional[str]) -> Optional[str]:
    if not header_value:
        return None
    parts = header_value.strip().split(" ", 1)
    if len(parts) == 2 and parts[0].lower() == "bearer" and parts[1].strip():
        return parts[1].strip()
    return None


class MCPBearerAuthMiddleware(BaseHTTPMiddleware):
    """
    ASGI middleware requiring a valid Twiggy Bearer JWT on every /mcp request.
    Sets request-scoped ContextVars so every MCP tool operates strictly under
    the authenticated user's identity — never trusting caller-supplied user IDs.
    """

    def __init__(self, app, protected_prefix: str = "/mcp"):
        super().__init__(app)
        self.protected_prefix = protected_prefix

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if not path.startswith(self.protected_prefix):
            return await call_next(request)

        # Allow CORS preflight requests through
        if request.method == "OPTIONS":
            return await call_next(request)

        token = extract_bearer_token(request.headers.get("authorization"))
        if not token:
            return JSONResponse(
                status_code=401,
                content={"error": "unauthorized", "message": "Bearer token required for Twiggy MCP endpoint."},
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            payload = decode_access_token(token)
            uid = payload.get("sub")
            if not uid:
                raise ValueError("Missing subject claim")
        except Exception:
            return JSONResponse(
                status_code=401,
                content={"error": "invalid_token", "message": "Invalid or expired bearer token."},
                headers={"WWW-Authenticate": "Bearer"},
            )

        t_tok = current_bearer_token.set(token)
        t_uid = current_user_id.set(uid)
        try:
            return await call_next(request)
        finally:
            current_bearer_token.reset(t_tok)
            current_user_id.reset(t_uid)
