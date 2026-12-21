"""
Code-enforced security & safety guardrails for Twiggy Genie.

All critical restrictions are enforced deterministically in Python code here —
never solely via LLM system prompts!

Enforces:
1. Dietary compatibility (veg, jain, eggetarian, nonveg) using explicit dataset fields.
2. Allergen safety — blocks any dish containing user's allergens OR whose allergen info is unknown.
3. Budget protection — enforces user's configured budget including all charges.
4. High-value order threshold (> ₹2,000) — requires explicit additional confirmation.
5. Restaurant open status & dish availability.
6. Order state machine transition rules.
"""
from typing import Iterable, List, Optional, Tuple

from backend.app.config import get_settings
from backend.app.models.entities import Dish, Restaurant, UserProfile

VALID_DIETS = {"veg", "jain", "eggetarian", "nonveg"}

# Valid order state machine transitions
ALLOWED_ORDER_TRANSITIONS = {
    "PLACED": {"ACCEPTED", "CANCELLED"},
    "ACCEPTED": {"PREPARING", "CANCELLED"},
    "PREPARING": {"OUT_FOR_DELIVERY", "CANCELLED"},
    "OUT_FOR_DELIVERY": {"DELIVERED"},
    "DELIVERED": set(),
    "CANCELLED": set(),
}

CANCELLABLE_STATES = {"PLACED", "ACCEPTED", "PREPARING"}
SIMULATOR_NEXT_STATE = {
    "PLACED": "ACCEPTED",
    "ACCEPTED": "PREPARING",
    "PREPARING": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
}


class GuardrailError(ValueError):
    """Raised when an ordering guardrail is violated."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def normalize_diet(diet: str) -> str:
    d = (diet or "veg").strip().lower()
    if d == "vegetarian":
        return "veg"
    if d in ("non-veg", "non_veg", "non-vegetarian"):
        return "nonveg"
    if d == "egg":
        return "eggetarian"
    return d


def is_dish_diet_compatible(dish: Dish, user_diet: str) -> Tuple[bool, Optional[str]]:
    """
    Strictly validates dish dietary compatibility using explicit dataset classifications.
    Never infers diet from dish names.
    """
    u_diet = normalize_diet(user_diet)
    d_diet = normalize_diet(dish.diet_type)

    if u_diet == "nonveg":
        return True, None
    if u_diet == "eggetarian":
        if d_diet in ("veg", "jain", "eggetarian"):
            return True, None
        return False, f"'{dish.name}' is classified as '{d_diet}', which is not compatible with an eggetarian diet."
    if u_diet == "veg":
        if d_diet in ("veg", "jain") and dish.is_veg:
            return True, None
        return False, f"'{dish.name}' is classified as '{d_diet}', which violates your vegetarian diet restriction."
    if u_diet == "jain":
        if d_diet == "jain" or (dish.is_jain_friendly and dish.is_veg):
            return True, None
        return False, f"'{dish.name}' is not Jain-compatible (classified as '{d_diet}', is_jain_friendly={dish.is_jain_friendly})."

    return False, f"Unknown diet profile '{user_diet}'."


def is_dish_allergen_safe(dish: Dish, user_allergens: Iterable[str]) -> Tuple[bool, Optional[str]]:
    """
    Checks allergen safety. If the user has ANY allergens listed:
    - Unknown allergen info (allergen_info_known=False) is BLOCKED (fail closed!).
    - Any intersection between dish allergens and user allergens is BLOCKED.
    """
    normalized_user = {a.strip().lower() for a in (user_allergens or []) if a and a.strip()}
    if not normalized_user:
        return True, None

    if not dish.allergen_info_known:
        return False, (
            f"Allergen information for '{dish.name}' is incomplete/unverified. "
            f"Blocked for your safety because your profile lists allergens: {sorted(normalized_user)}."
        )

    dish_allergens = {a.strip().lower() for a in (dish.allergens or []) if a and a.strip()}
    conflicts = sorted(normalized_user.intersection(dish_allergens))
    if conflicts:
        return False, (
            f"'{dish.name}' contains restricted allergen(s): {', '.join(conflicts)}. "
            "Blocked by allergen protection."
        )
    return True, None


def validate_dish_for_user(
    dish: Dish,
    restaurant: Restaurant,
    profile: UserProfile,
    diet_override: Optional[str] = None,
) -> None:
    """Raises GuardrailError if dish cannot be added to user's cart."""
    if not restaurant.is_open:
        raise GuardrailError(
            "restaurant_closed",
            f"'{restaurant.name}' is currently closed ({restaurant.opening_time}-{restaurant.closing_time}). Ordering is blocked.",
        )
    if not dish.is_available:
        raise GuardrailError(
            "dish_unavailable",
            f"'{dish.name}' is currently unavailable at '{restaurant.name}'.",
        )

    # Strictest diet applies: never allow a diet override to weaken user's profile restriction
    diet_strictness = {"jain": 3, "veg": 2, "eggetarian": 1, "nonveg": 0}
    user_diet = normalize_diet(profile.diet)
    effective_diet = user_diet
    if diet_override:
        override = normalize_diet(diet_override)
        if diet_strictness.get(override, -1) > diet_strictness.get(user_diet, -1):
            effective_diet = override

    diet_ok, diet_err = is_dish_diet_compatible(dish, effective_diet)
    if not diet_ok:
        raise GuardrailError("diet_violation", diet_err or "Diet restriction violated.")

    allergen_ok, allergen_err = is_dish_allergen_safe(dish, profile.allergens or [])
    if not allergen_ok:
        code = "unknown_allergen" if not dish.allergen_info_known else "allergen_violation"
        raise GuardrailError(code, allergen_err or "Allergen restriction violated.")


def check_budget(total_amount: float, user_budget: float) -> Tuple[bool, Optional[str]]:
    if total_amount > float(user_budget):
        return False, (
            f"Cart total ₹{total_amount:.2f} (including delivery, packaging, and taxes) "
            f"exceeds your budget of ₹{float(user_budget):.2f}."
        )
    return True, None


def requires_high_value_confirmation(total_amount: float) -> bool:
    threshold = get_settings().high_value_budget_threshold_inr
    return total_amount > threshold


def can_transition_order(current_status: str, target_status: str) -> bool:
    return target_status in ALLOWED_ORDER_TRANSITIONS.get(current_status, set())
