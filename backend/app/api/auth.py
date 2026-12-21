from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.models.entities import Address, Cart, User, UserProfile
from backend.app.schemas.api import (
    AddressCreateRequest,
    AddressResponse,
    LoginRequest,
    ProfileResponse,
    ProfileUpdateRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from backend.app.security.auth import create_access_token, get_current_user, hash_password, verify_password
from backend.app.services.commerce import ensure_user_profile_and_cart, get_user_usuals

router = APIRouter(prefix="/api/auth", tags=["Authentication & Profile"])


def _serialize_user(db: Session, user: User) -> UserResponse:
    profile, _ = ensure_user_profile_and_cart(db, user)
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_eval_user=user.is_eval_user,
        profile=ProfileResponse.model_validate(profile),
        addresses=[AddressResponse.model_validate(a) for a in user.addresses],
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(status_code=409, detail="An account with this email already exists.")

    user = User(
        email=email,
        full_name=payload.full_name.strip(),
        hashed_password=hash_password(payload.password),
        is_eval_user=False,
    )
    db.add(user)
    db.flush()

    db.add(
        UserProfile(
            user_id=user.id,
            diet=payload.diet,
            allergens=payload.allergens,
            city=payload.city.strip(),
            default_budget=payload.default_budget,
        )
    )
    db.add(Cart(user_id=user.id))
    if payload.address_line1:
        db.add(
            Address(
                user_id=user.id,
                label="Home",
                line1=payload.address_line1.strip(),
                city=payload.city.strip(),
                is_default=True,
            )
        )
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, user.email, is_eval=False)
    return TokenResponse(access_token=token, user=_serialize_user(db, user))


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled.")

    token = create_access_token(user.id, user.email, is_eval=user.is_eval_user)
    return TokenResponse(access_token=token, user=_serialize_user(db, user))


@router.get("/me", response_model=UserResponse)
def get_me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _serialize_user(db, user)


@router.put("/profile", response_model=UserResponse)
def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    profile, _ = ensure_user_profile_and_cart(db, user)
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip()
    if payload.diet is not None:
        profile.diet = payload.diet
    if payload.allergens is not None:
        profile.allergens = payload.allergens
    if payload.city is not None:
        profile.city = payload.city.strip()
    if payload.default_budget is not None:
        profile.default_budget = payload.default_budget
    if payload.spice_preference is not None:
        profile.spice_preference = payload.spice_preference.strip().lower()
    if payload.phone is not None:
        profile.phone = payload.phone.strip()

    db.commit()
    db.refresh(user)
    return _serialize_user(db, user)


@router.post("/addresses", response_model=AddressResponse, status_code=status.HTTP_201_CREATED)
def add_address(
    payload: AddressCreateRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.is_default:
        db.query(Address).filter(Address.user_id == user.id).update({"is_default": False})
    addr = Address(
        user_id=user.id,
        label=payload.label.strip(),
        line1=payload.line1.strip(),
        area=payload.area.strip() if payload.area else None,
        city=payload.city.strip(),
        pincode=payload.pincode.strip() if payload.pincode else None,
        is_default=payload.is_default,
    )
    db.add(addr)
    db.commit()
    db.refresh(addr)
    return AddressResponse.model_validate(addr)


@router.get("/usuals")
def get_usuals(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"usuals": get_user_usuals(db, user)}
