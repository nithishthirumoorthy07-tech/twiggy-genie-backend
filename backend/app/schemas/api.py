"""Pydantic request/response schemas for Twiggy Genie API."""
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator

AllowedDiet = Literal["veg", "jain", "eggetarian", "nonveg"]


# ---------------- Auth & Profile ----------------

class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)
    full_name: str = Field(default="Twiggy User", min_length=1, max_length=150)
    city: str = Field(default="Salem", min_length=2, max_length=100)
    diet: AllowedDiet = "veg"
    allergens: List[str] = Field(default_factory=list)
    default_budget: float = Field(default=500.0, gt=0, le=50000)
    address_line1: Optional[str] = None

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, v: List[str]) -> List[str]:
        return sorted({a.strip().lower() for a in v if a and a.strip()})


class LoginRequest(BaseModel):
    email: str
    password: str


class ProfileUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=1, max_length=150)
    diet: Optional[AllowedDiet] = None
    allergens: Optional[List[str]] = None
    city: Optional[str] = Field(default=None, min_length=2, max_length=100)
    default_budget: Optional[float] = Field(default=None, gt=0, le=50000)
    spice_preference: Optional[str] = None
    phone: Optional[str] = None

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        if v is None:
            return None
        return sorted({a.strip().lower() for a in v if a and a.strip()})


class AddressCreateRequest(BaseModel):
    label: str = Field(default="Home", max_length=64)
    line1: str = Field(..., min_length=3, max_length=255)
    area: Optional[str] = None
    city: str = Field(..., min_length=2, max_length=100)
    pincode: Optional[str] = None
    is_default: bool = True


class AddressResponse(BaseModel):
    id: str
    label: str
    line1: str
    area: Optional[str] = None
    city: str
    pincode: Optional[str] = None
    is_default: bool

    model_config = {"from_attributes": True}


class ProfileResponse(BaseModel):
    diet: str
    allergens: List[str]
    city: str
    default_budget: float
    spice_preference: Optional[str] = None
    phone: Optional[str] = None

    model_config = {"from_attributes": True}


class UserResponse(BaseModel):
    id: str
    email: str
    full_name: str
    is_eval_user: bool
    profile: ProfileResponse
    addresses: List[AddressResponse] = Field(default_factory=list)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


# ---------------- Required Evaluation Token Endpoint ----------------

class EvalTokenRequest(BaseModel):
    diet: AllowedDiet = "veg"
    allergens: List[str] = Field(default_factory=list)
    city: str = Field(default="Salem", min_length=2, max_length=100)
    budget: float = Field(default=500.0, gt=0, le=50000)

    @field_validator("allergens")
    @classmethod
    def normalize_allergens(cls, v: List[str]) -> List[str]:
        return sorted({a.strip().lower() for a in v if a and a.strip()})


class EvalTokenResponse(BaseModel):
    token: str


# ---------------- Cart ----------------

class CartAddRequest(BaseModel):
    dish_id: str = Field(..., min_length=1)
    quantity: int = Field(default=1, ge=1, le=20)
    notes: Optional[str] = None
    max_budget: Optional[float] = Field(default=None, gt=0)


class CartItemUpdateRequest(BaseModel):
    quantity: int = Field(..., ge=0, le=20)


# ---------------- Order ----------------

class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(..., min_length=8)
    delivery_address: Optional[str] = None
    high_value_confirmed: bool = False


class CancelOrderRequest(BaseModel):
    reason: Optional[str] = "Cancelled by user"


# ---------------- Chat ----------------

class ChatMessageItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    history: List[ChatMessageItem] = Field(default_factory=list)
    stream: bool = False


class ToolTraceEvent(BaseModel):
    tool: str
    label: str
    args: Dict[str, Any] = Field(default_factory=dict)
    status: str = "ok"
    summary: str = ""
    result: Optional[Any] = None


class ChatResponse(BaseModel):
    reply: str
    tool_trace: List[ToolTraceEvent] = Field(default_factory=list)
    cart: Optional[Dict[str, Any]] = None
    confirmation: Optional[Dict[str, Any]] = None
    active_order: Optional[Dict[str, Any]] = None
    used_model: str = "gemini"
    timestamp: datetime
