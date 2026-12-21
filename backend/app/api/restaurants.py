from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.models.entities import User
from backend.app.security.auth import bearer_scheme, decode_access_token
from backend.app.security.guardrails import GuardrailError
from backend.app.services.commerce import get_restaurant_menu, search_restaurants

router = APIRouter(prefix="/api/restaurants", tags=["Restaurants & Menu"])


def _optional_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Optional[User]:
    if not credentials or not credentials.credentials:
        return None
    try:
        payload = decode_access_token(credentials.credentials)
        uid = payload.get("sub")
        if uid:
            return db.query(User).filter(User.id == uid, User.is_active.is_(True)).first()
    except HTTPException:
        return None
    return None


@router.get("")
def list_or_search_restaurants(
    query: Optional[str] = Query(default=None),
    city: Optional[str] = Query(default=None),
    cuisine: Optional[str] = Query(default=None),
    diet: Optional[str] = Query(default=None),
    max_price: Optional[float] = Query(default=None, gt=0),
    min_rating: Optional[float] = Query(default=None, ge=0, le=5),
    max_eta_min: Optional[int] = Query(default=None, gt=0),
    spice_level: Optional[str] = Query(default=None),
    exclude_allergens: Optional[str] = Query(default=None, description="Comma-separated allergens"),
    only_open: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(_optional_user),
):
    allergens_list = (
        [a.strip().lower() for a in exclude_allergens.split(",") if a.strip()]
        if exclude_allergens
        else None
    )
    results = search_restaurants(
        db=db,
        user=user,
        query=query,
        city=city,
        cuisine=cuisine,
        diet=diet,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_min=max_eta_min,
        spice_level=spice_level,
        exclude_allergens=allergens_list,
        only_open=only_open,
        limit=limit,
    )
    return {"count": len(results), "restaurants": results}


@router.get("/{restaurant_id}")
def restaurant_detail(
    restaurant_id: str,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(_optional_user),
):
    try:
        return get_restaurant_menu(db, restaurant_id, user=user)
    except GuardrailError as err:
        raise HTTPException(status_code=404, detail={"code": err.code, "message": err.message})


@router.get("/{restaurant_id}/menu")
def restaurant_menu(
    restaurant_id: str,
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(_optional_user),
):
    try:
        return get_restaurant_menu(db, restaurant_id, user=user)
    except GuardrailError as err:
        raise HTTPException(status_code=404, detail={"code": err.code, "message": err.message})
