"""
Required Evaluation Token Endpoint:
    POST /api/eval/token

Creates a fresh isolated user for every request, persists the submitted
profile (diet, allergens, city, budget), and returns {"token": "<jwt>"}
usable directly as the Bearer token for BOTH REST API and /mcp.
"""
import secrets
import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.models.entities import Cart, User, UserProfile
from backend.app.schemas.api import EvalTokenRequest, EvalTokenResponse
from backend.app.security.auth import create_access_token, hash_password

router = APIRouter(prefix="/api/eval", tags=["Evaluation"])


@router.post("/token", response_model=EvalTokenResponse, status_code=status.HTTP_201_CREATED)
def create_eval_token(payload: EvalTokenRequest, db: Session = Depends(get_db)):
    suffix = uuid.uuid4().hex[:12]
    email = f"eval_{suffix}@twiggy-eval.local"
    random_pw = secrets.token_urlsafe(24)

    user = User(
        email=email,
        full_name=f"Eval User ({payload.diet}, {payload.city})",
        hashed_password=hash_password(random_pw),
        is_eval_user=True,
        is_active=True,
    )
    db.add(user)
    db.flush()

    db.add(
        UserProfile(
            user_id=user.id,
            diet=payload.diet,
            allergens=payload.allergens,
            city=payload.city.strip(),
            default_budget=float(payload.budget),
        )
    )
    db.add(Cart(user_id=user.id))
    db.commit()

    token = create_access_token(user_id=user.id, email=user.email, is_eval=True)
    return EvalTokenResponse(token=token)
