"""
Relational SQLAlchemy schema for Twiggy Genie.

Entities:
- users, user_profiles, addresses
- restaurants, dishes
- carts, cart_items
- orders, order_items, order_status_history, order_confirmations
- user_preferences, evaluation_runs
"""
from datetime import datetime, timezone
import uuid

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from backend.app.database.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str = "") -> str:
    raw = uuid.uuid4().hex
    return f"{prefix}_{raw[:16]}" if prefix else raw


class User(Base):
    __tablename__ = "users"

    id = Column(String(64), primary_key=True, default=lambda: new_id("usr"))
    email = Column(String(255), unique=True, nullable=False, index=True)
    full_name = Column(String(150), nullable=False, default="Twiggy User")
    hashed_password = Column(String(255), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    is_eval_user = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    profile = relationship("UserProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    addresses = relationship("Address", back_populates="user", cascade="all, delete-orphan")
    cart = relationship("Cart", back_populates="user", uselist=False, cascade="all, delete-orphan")
    orders = relationship("Order", back_populates="user", cascade="all, delete-orphan")
    confirmations = relationship("OrderConfirmation", back_populates="user", cascade="all, delete-orphan")
    preferences = relationship("UserPreference", back_populates="user", cascade="all, delete-orphan")


class UserProfile(Base):
    __tablename__ = "user_profiles"

    id = Column(String(64), primary_key=True, default=lambda: new_id("prf"))
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    diet = Column(String(32), nullable=False, default="veg")  # veg | jain | eggetarian | nonveg
    allergens = Column(JSON, nullable=False, default=list)  # list of lowercase strings
    city = Column(String(100), nullable=False, default="Salem")
    default_budget = Column(Float, nullable=False, default=500.0)
    spice_preference = Column(String(32), nullable=True)  # mild | medium | spicy | extra_spicy
    phone = Column(String(32), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="profile")


class Address(Base):
    __tablename__ = "addresses"

    id = Column(String(64), primary_key=True, default=lambda: new_id("adr"))
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    label = Column(String(64), nullable=False, default="Home")
    line1 = Column(String(255), nullable=False)
    area = Column(String(120), nullable=True)
    city = Column(String(100), nullable=False, index=True)
    pincode = Column(String(16), nullable=True)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    is_default = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    user = relationship("User", back_populates="addresses")


class Restaurant(Base):
    __tablename__ = "restaurants"

    id = Column(String(64), primary_key=True)
    name = Column(String(200), nullable=False, index=True)
    description = Column(Text, nullable=False, default="")
    city = Column(String(100), nullable=False, index=True)
    area = Column(String(120), nullable=False, default="Central")
    cuisines = Column(JSON, nullable=False, default=list)  # list[str]
    is_pure_veg = Column(Boolean, nullable=False, default=False)
    is_jain_friendly = Column(Boolean, nullable=False, default=False)
    rating = Column(Float, nullable=False, default=4.0, index=True)
    review_count = Column(Integer, nullable=False, default=0)
    price_for_two = Column(Float, nullable=False, default=400.0)
    distance_km = Column(Float, nullable=False, default=3.0)
    avg_prep_time_min = Column(Integer, nullable=False, default=18)
    is_open = Column(Boolean, nullable=False, default=True, index=True)
    opening_time = Column(String(16), nullable=False, default="09:00")
    closing_time = Column(String(16), nullable=False, default="23:00")
    image_url = Column(String(500), nullable=True)
    dataset_source = Column(String(64), nullable=False, default="dev_fixture")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    dishes = relationship("Dish", back_populates="restaurant", cascade="all, delete-orphan")

    __table_args__ = (
        Index("ix_restaurants_city_open", "city", "is_open"),
    )


class Dish(Base):
    __tablename__ = "dishes"

    id = Column(String(64), primary_key=True)
    restaurant_id = Column(String(64), ForeignKey("restaurants.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(200), nullable=False, index=True)
    description = Column(Text, nullable=False, default="")
    price = Column(Float, nullable=False, index=True)
    cuisine = Column(String(100), nullable=False, index=True)
    category = Column(String(100), nullable=False, default="Main Course")
    diet_type = Column(String(32), nullable=False, index=True)  # veg | jain | eggetarian | nonveg
    is_veg = Column(Boolean, nullable=False, default=True)
    is_jain_friendly = Column(Boolean, nullable=False, default=False)
    spice_level = Column(String(32), nullable=False, default="medium")  # mild | medium | spicy | extra_spicy
    # allergen_info_known=False means allergen list is unknown/missing and MUST NOT be treated as safe!
    allergen_info_known = Column(Boolean, nullable=False, default=True)
    allergens = Column(JSON, nullable=False, default=list)  # list of lowercase strings
    prep_time_min = Column(Integer, nullable=False, default=15)
    rating = Column(Float, nullable=False, default=4.0)
    is_available = Column(Boolean, nullable=False, default=True, index=True)
    image_url = Column(String(500), nullable=True)
    dataset_source = Column(String(64), nullable=False, default="dev_fixture")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    restaurant = relationship("Restaurant", back_populates="dishes")

    __table_args__ = (
        Index("ix_dishes_rest_avail", "restaurant_id", "is_available"),
        Index("ix_dishes_diet_price", "diet_type", "price"),
    )


class Cart(Base):
    __tablename__ = "carts"

    id = Column(String(64), primary_key=True, default=lambda: new_id("crt"))
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    restaurant_id = Column(String(64), ForeignKey("restaurants.id", ondelete="SET NULL"), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="cart")
    restaurant = relationship("Restaurant")
    items = relationship("CartItem", back_populates="cart", cascade="all, delete-orphan")


class CartItem(Base):
    __tablename__ = "cart_items"

    id = Column(String(64), primary_key=True, default=lambda: new_id("cit"))
    cart_id = Column(String(64), ForeignKey("carts.id", ondelete="CASCADE"), nullable=False, index=True)
    dish_id = Column(String(64), ForeignKey("dishes.id", ondelete="CASCADE"), nullable=False)
    quantity = Column(Integer, nullable=False, default=1)
    unit_price = Column(Float, nullable=False)
    notes = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    cart = relationship("Cart", back_populates="items")
    dish = relationship("Dish")

    __table_args__ = (
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_dish"),
    )


class OrderConfirmation(Base):
    """
    Server-side, single-use, user-bound, cart-snapshot-bound confirmation token.
    Generated ONLY by preview_order and consumed atomically by place_order.
    """
    __tablename__ = "order_confirmations"

    id = Column(String(64), primary_key=True)  # e.g. cfm_<cryptographic token>
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id = Column(String(64), ForeignKey("restaurants.id", ondelete="SET NULL"), nullable=True)
    cart_snapshot_hash = Column(String(128), nullable=False)
    cart_snapshot = Column(JSON, nullable=False)
    subtotal = Column(Float, nullable=False)
    charges = Column(Float, nullable=False)
    total_amount = Column(Float, nullable=False)
    estimated_delivery_min = Column(Integer, nullable=False)
    requires_high_value_ack = Column(Boolean, nullable=False, default=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    is_consumed = Column(Boolean, nullable=False, default=False, index=True)
    order_id = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    user = relationship("User", back_populates="confirmations")


class Order(Base):
    __tablename__ = "orders"

    id = Column(String(64), primary_key=True, default=lambda: new_id("ord"))
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id = Column(String(64), ForeignKey("restaurants.id", ondelete="SET NULL"), nullable=True)
    restaurant_name = Column(String(200), nullable=False)
    delivery_address = Column(Text, nullable=False, default="Default city address")
    status = Column(String(32), nullable=False, default="PLACED", index=True)
    subtotal = Column(Float, nullable=False)
    delivery_fee = Column(Float, nullable=False, default=0.0)
    packaging_fee = Column(Float, nullable=False, default=0.0)
    taxes = Column(Float, nullable=False, default=0.0)
    total_amount = Column(Float, nullable=False)
    estimated_delivery_min = Column(Integer, nullable=False)
    confirmation_id = Column(String(64), unique=True, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    user = relationship("User", back_populates="orders")
    items = relationship("OrderItem", back_populates="order", cascade="all, delete-orphan")
    history = relationship("OrderStatusHistory", back_populates="order", cascade="all, delete-orphan", order_by="OrderStatusHistory.created_at")


class OrderItem(Base):
    __tablename__ = "order_items"

    id = Column(String(64), primary_key=True, default=lambda: new_id("oit"))
    order_id = Column(String(64), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    dish_id = Column(String(64), nullable=False)
    dish_name = Column(String(200), nullable=False)
    quantity = Column(Integer, nullable=False)
    unit_price = Column(Float, nullable=False)
    line_total = Column(Float, nullable=False)
    diet_type = Column(String(32), nullable=False, default="veg")
    spice_level = Column(String(32), nullable=False, default="medium")

    order = relationship("Order", back_populates="items")


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"

    id = Column(String(64), primary_key=True, default=lambda: new_id("osh"))
    order_id = Column(String(64), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, index=True)
    status = Column(String(32), nullable=False)
    note = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    order = relationship("Order", back_populates="history")


class UserPreference(Base):
    """Stores genuine learned preference memory from past orders (Bonus G2)."""
    __tablename__ = "user_preferences"

    id = Column(String(64), primary_key=True, default=lambda: new_id("upf"))
    user_id = Column(String(64), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    restaurant_id = Column(String(64), nullable=True)
    restaurant_name = Column(String(200), nullable=True)
    dish_id = Column(String(64), nullable=True)
    dish_name = Column(String(200), nullable=True)
    order_count = Column(Integer, nullable=False, default=1)
    last_ordered_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    user = relationship("User", back_populates="preferences")

    __table_args__ = (
        UniqueConstraint("user_id", "dish_id", name="uq_user_pref_dish"),
    )


class EvaluationRun(Base):
    __tablename__ = "evaluation_runs"

    id = Column(String(64), primary_key=True, default=lambda: new_id("evl"))
    run_name = Column(String(120), nullable=False, default="eval_run")
    total_cases = Column(Integer, nullable=False, default=0)
    passed_cases = Column(Integer, nullable=False, default=0)
    constraint_violations = Column(Integer, nullable=False, default=0)
    avg_tool_calls = Column(Float, nullable=False, default=0.0)
    avg_latency_ms = Column(Float, nullable=False, default=0.0)
    estimated_cost_usd = Column(Float, nullable=False, default=0.0)
    details = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
