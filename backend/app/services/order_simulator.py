"""
Background Order-Status Simulator.
Advances active orders through the valid state machine:
PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
"""
import asyncio
import logging

from backend.app.config import get_settings
from backend.app.database.session import SessionLocal
from backend.app.models.entities import Order, OrderStatusHistory
from backend.app.security.guardrails import SIMULATOR_NEXT_STATE, can_transition_order

logger = logging.getLogger("twiggy.simulator")

_STATE_NOTES = {
    "ACCEPTED": "Restaurant accepted your order and queued preparation.",
    "PREPARING": "Chef is freshly preparing your dishes.",
    "OUT_FOR_DELIVERY": "Delivery partner picked up your order and is on the way.",
    "DELIVERED": "Order delivered! Enjoy your meal.",
}


def advance_orders_once() -> int:
    """Single deterministic tick — also usable in tests."""
    db = SessionLocal()
    advanced = 0
    try:
        active = db.query(Order).filter(Order.status.in_(list(SIMULATOR_NEXT_STATE.keys()))).all()
        for order in active:
            nxt = SIMULATOR_NEXT_STATE.get(order.status)
            if nxt and can_transition_order(order.status, nxt):
                order.status = nxt
                db.add(OrderStatusHistory(order_id=order.id, status=nxt, note=_STATE_NOTES.get(nxt, "")))
                advanced += 1
        if advanced:
            db.commit()
    except Exception:
        db.rollback()
        logger.exception("Error advancing simulated orders")
    finally:
        db.close()
    return advanced


async def order_simulator_loop(stop_event: asyncio.Event) -> None:
    settings = get_settings()
    interval = max(5, int(settings.order_simulator_interval_seconds))
    logger.info("Order simulator started (interval=%ss)", interval)
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            advance_orders_once()
    logger.info("Order simulator stopped")
