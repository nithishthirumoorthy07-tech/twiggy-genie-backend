import asyncio
import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.app.database.session import SessionLocal, get_db
from backend.app.models.entities import User
from backend.app.schemas.api import CancelOrderRequest, PlaceOrderRequest
from backend.app.security.auth import get_current_user
from backend.app.security.guardrails import GuardrailError
from backend.app.services.commerce import (
    cancel_order,
    list_orders,
    place_order,
    preview_order,
    track_order,
)

router = APIRouter(prefix="/api/orders", tags=["Orders"])


@router.post("/preview")
def preview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        return preview_order(db, user)
    except GuardrailError as err:
        raise HTTPException(status_code=400, detail={"code": err.code, "message": err.message})


@router.post("/place")
def place(
    payload: PlaceOrderRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return place_order(
            db,
            user,
            confirmation_id=payload.confirmation_id,
            delivery_address=payload.delivery_address,
            high_value_confirmed=payload.high_value_confirmed,
        )
    except GuardrailError as err:
        status_map = {
            "cross_user_isolation": 403,
            "not_found": 404,
            "duplicate_confirmation": 409,
        }
        raise HTTPException(
            status_code=status_map.get(err.code, 400),
            detail={"code": err.code, "message": err.message},
        )


@router.get("")
def get_orders(
    limit: int = Query(default=20, ge=1, le=50),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return {"orders": list_orders(db, user, limit=limit)}


@router.get("/track")
def track_latest_or_by_id(
    order_id: Optional[str] = Query(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return track_order(db, user, order_id=order_id)
    except GuardrailError as err:
        raise HTTPException(status_code=404, detail={"code": err.code, "message": err.message})


@router.get("/{order_id}/stream")
async def stream_order_status(order_id: str, user: User = Depends(get_current_user)):
    """Bonus G3: Live order status updates pushed over Server-Sent Events (SSE)."""
    async def event_gen():
        last_status = None
        for _ in range(30):
            db = SessionLocal()
            try:
                data = track_order(db, user, order_id=order_id)
            except GuardrailError as err:
                yield f"event: error\ndata: {json.dumps({'code': err.code, 'message': err.message})}\n\n"
                return
            finally:
                db.close()

            if data["status"] != last_status:
                last_status = data["status"]
                yield f"event: status\ndata: {json.dumps(data)}\n\n"
            if last_status in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(5)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@router.get("/{order_id}")
def get_order_by_id(
    order_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return track_order(db, user, order_id=order_id)
    except GuardrailError as err:
        raise HTTPException(status_code=404, detail={"code": err.code, "message": err.message})


@router.post("/{order_id}/cancel")
def cancel(
    order_id: str,
    payload: CancelOrderRequest = CancelOrderRequest(),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return cancel_order(db, user, order_id=order_id, reason=payload.reason or "Cancelled by user")
    except GuardrailError as err:
        code = 404 if err.code == "not_found" else 400
        raise HTTPException(status_code=code, detail={"code": err.code, "message": err.message})
