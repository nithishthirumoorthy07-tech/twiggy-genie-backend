import json

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.models.entities import User
from backend.app.schemas.api import ChatRequest, ChatResponse
from backend.app.security.auth import get_current_user
from backend.app.services.agent import run_chat_turn

router = APIRouter(prefix="/api/chat", tags=["Genie AI Agent"])


@router.post("", response_model=ChatResponse)
def chat(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    history = [{"role": h.role, "content": h.content} for h in payload.history]
    return run_chat_turn(db=db, user=user, message=payload.message, history=history)


@router.post("/stream")
def chat_stream(
    payload: ChatRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Bonus G1: Streams real tool-trace events followed by the assistant reply via SSE."""
    history = [{"role": h.role, "content": h.content} for h in payload.history]
    result = run_chat_turn(db=db, user=user, message=payload.message, history=history)

    def event_stream():
        for evt in result["tool_trace"]:
            yield f"event: tool\ndata: {json.dumps(evt, default=str)}\n\n"
        # Stream final payload
        payload_out = {
            "reply": result["reply"],
            "cart": result["cart"],
            "confirmation": result["confirmation"],
            "active_order": result["active_order"],
            "used_model": result["used_model"],
            "timestamp": result["timestamp"].isoformat(),
        }
        yield f"event: reply\ndata: {json.dumps(payload_out, default=str)}\n\n"
        yield "event: done\ndata: {}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
