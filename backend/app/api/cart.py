from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.models.entities import User
from backend.app.schemas.api import CartAddRequest, CartItemUpdateRequest
from backend.app.security.auth import get_current_user
from backend.app.security.guardrails import GuardrailError
from backend.app.services.commerce import (
    add_to_cart,
    clear_cart,
    remove_from_cart,
    update_cart_item,
    view_cart,
)

router = APIRouter(prefix="/api/cart", tags=["Cart"])


@router.get("")
def get_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return view_cart(db, user)


@router.post("/items")
def add_item(
    payload: CartAddRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return add_to_cart(
            db,
            user,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
            notes=payload.notes,
            max_budget=payload.max_budget,
        )
    except GuardrailError as err:
        code = 404 if err.code == "not_found" else 400
        raise HTTPException(status_code=code, detail={"code": err.code, "message": err.message})


@router.put("/items/{dish_id}")
def update_item(
    dish_id: str,
    payload: CartItemUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return update_cart_item(db, user, dish_id=dish_id, quantity=payload.quantity)
    except GuardrailError as err:
        code = 404 if err.code == "not_found" else 400
        raise HTTPException(status_code=code, detail={"code": err.code, "message": err.message})


@router.delete("/items/{dish_id}")
def delete_item(
    dish_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    try:
        return remove_from_cart(db, user, dish_id=dish_id)
    except GuardrailError as err:
        raise HTTPException(status_code=404, detail={"code": err.code, "message": err.message})


@router.delete("")
def empty_cart(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return clear_cart(db, user)
