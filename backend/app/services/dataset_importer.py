"""
Dataset importer supporting both JSON and CSV formats for restaurants & dishes.
Enforces:
- Field validation & missing-value handling
- Duplicate detection
- Referential integrity (dishes must belong to existing restaurants)
- Explicit allergen_info_known flag (missing allergen info is NEVER assumed safe)
- Detailed import logging
"""
import csv
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Tuple

from sqlalchemy.orm import Session

from backend.app.config import get_settings
from backend.app.models.entities import Dish, Restaurant

logger = logging.getLogger("twiggy.dataset")

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RESTAURANTS_FILE = PROJECT_ROOT / "dataset" / "restaurants" / "dev_restaurants.json"
DEFAULT_DISHES_FILE = PROJECT_ROOT / "dataset" / "dishes" / "dev_dishes.json"


def _load_records(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        raise FileNotFoundError(f"Dataset file not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".json":
        with path.open("r", encoding="utf-8") as f:
            data = json.load(f)
            if isinstance(data, dict):
                # Support wrapped {"restaurants": [...]} or {"dishes": [...]}
                for key in ("restaurants", "dishes", "items", "data"):
                    if key in data and isinstance(data[key], list):
                        return data[key]
                return [data]
            return data if isinstance(data, list) else []
    elif suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))
    raise ValueError(f"Unsupported dataset format: {suffix}. Use .json or .csv")


def _parse_bool(val: Any, default: bool = False) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return default
    s = str(val).strip().lower()
    if s in ("true", "1", "yes", "y"):
        return True
    if s in ("false", "0", "no", "n"):
        return False
    return default


def _parse_list(val: Any) -> Tuple[List[str], bool]:
    """Returns (normalized_list, was_known)."""
    if val is None:
        return [], False
    if isinstance(val, list):
        return [str(x).strip().lower() for x in val if str(x).strip()], True
    s = str(val).strip()
    if s == "" or s.lower() in ("unknown", "null", "none", "n/a"):
        return [], False
    if s.startswith("["):
        try:
            parsed = json.loads(s)
            if isinstance(parsed, list):
                return [str(x).strip().lower() for x in parsed if str(x).strip()], True
        except Exception:
            pass
    return [x.strip().lower() for x in s.split(",") if x.strip()], True


def _normalize_diet(raw: Dict[str, Any]) -> str:
    diet = str(raw.get("diet_type") or raw.get("diet") or "").strip().lower()
    if diet in ("jain",):
        return "jain"
    if diet in ("eggetarian", "egg"):
        return "eggetarian"
    if diet in ("nonveg", "non-veg", "non_veg", "non-vegetarian"):
        return "nonveg"
    if diet in ("veg", "vegetarian"):
        return "jain" if _parse_bool(raw.get("is_jain_friendly"), False) else "veg"
    is_jain = _parse_bool(raw.get("is_jain_friendly"), False)
    if is_jain:
        return "jain"
    is_veg = _parse_bool(raw.get("is_veg"), False)
    return "veg" if is_veg else "nonveg"


def import_dataset(
    db: Session,
    restaurants_path: str | None = None,
    dishes_path: str | None = None,
) -> Dict[str, Any]:
    settings = get_settings()
    r_path = Path(restaurants_path or settings.dataset_restaurants_path or DEFAULT_RESTAURANTS_FILE)
    d_path = Path(dishes_path or settings.dataset_dishes_path or DEFAULT_DISHES_FILE)

    stats = {
        "restaurants_file": str(r_path),
        "dishes_file": str(d_path),
        "restaurants_inserted": 0,
        "restaurants_skipped": 0,
        "dishes_inserted": 0,
        "dishes_skipped": 0,
        "integrity_errors": 0,
        "unknown_allergen_dishes": 0,
        "source": "competition" if (restaurants_path or settings.dataset_restaurants_path) else "dev_fixture",
    }

    r_records = _load_records(r_path)
    seen_rest_ids = {row[0] for row in db.query(Restaurant.id).all()}

    for raw in r_records:
        rid = str(raw.get("id") or raw.get("restaurant_id") or "").strip()
        if not rid or rid in seen_rest_ids:
            stats["restaurants_skipped"] += 1
            continue
        cuisines_raw = raw.get("cuisines", [])
        if isinstance(cuisines_raw, str):
            cuisines = [c.strip() for c in cuisines_raw.split(",") if c.strip()]
        else:
            cuisines = [str(c).strip() for c in (cuisines_raw or []) if str(c).strip()]

        restaurant = Restaurant(
            id=rid,
            name=str(raw.get("name") or "Unnamed Restaurant").strip(),
            description=str(raw.get("description") or "").strip(),
            city=str(raw.get("city") or "Salem").strip(),
            area=str(raw.get("area") or "Central").strip(),
            cuisines=cuisines,
            is_pure_veg=_parse_bool(raw.get("is_pure_veg"), False),
            is_jain_friendly=_parse_bool(raw.get("is_jain_friendly"), False),
            rating=float(raw.get("rating") or 4.0),
            review_count=int(raw.get("review_count") or 0),
            price_for_two=float(raw.get("price_for_two") or 400.0),
            distance_km=float(raw.get("distance_km") or 3.0),
            avg_prep_time_min=int(raw.get("avg_prep_time_min") or 15),
            is_open=_parse_bool(raw.get("is_open"), True),
            opening_time=str(raw.get("opening_time") or "09:00"),
            closing_time=str(raw.get("closing_time") or "23:00"),
            image_url=raw.get("image_url"),
            dataset_source=str(raw.get("dataset_source") or stats["source"]),
        )
        db.add(restaurant)
        seen_rest_ids.add(rid)
        stats["restaurants_inserted"] += 1

    db.flush()

    d_records = _load_records(d_path)
    seen_dish_ids = {row[0] for row in db.query(Dish.id).all()}

    for raw in d_records:
        did = str(raw.get("id") or raw.get("dish_id") or "").strip()
        rid = str(raw.get("restaurant_id") or "").strip()
        if not did or did in seen_dish_ids:
            stats["dishes_skipped"] += 1
            continue
        if rid not in seen_rest_ids:
            logger.warning("Skipping dish %s: missing restaurant_id %s", did, rid)
            stats["integrity_errors"] += 1
            continue

        allergen_known_explicit = raw.get("allergen_info_known")
        allergens, inferred_known = _parse_list(raw.get("allergens"))
        allergen_info_known = (
            _parse_bool(allergen_known_explicit, True)
            if allergen_known_explicit is not None
            else inferred_known
        )
        if not allergen_info_known:
            stats["unknown_allergen_dishes"] += 1

        diet_type = _normalize_diet(raw)
        spice = str(raw.get("spice_level") or "medium").strip().lower()
        if spice not in ("mild", "medium", "spicy", "extra_spicy"):
            spice = "medium"

        dish = Dish(
            id=did,
            restaurant_id=rid,
            name=str(raw.get("name") or "Unnamed Dish").strip(),
            description=str(raw.get("description") or "").strip(),
            price=float(raw.get("price") or 0.0),
            cuisine=str(raw.get("cuisine") or "Indian").strip(),
            category=str(raw.get("category") or "Main Course").strip(),
            diet_type=diet_type,
            is_veg=diet_type in ("veg", "jain"),
            is_jain_friendly=diet_type == "jain" or _parse_bool(raw.get("is_jain_friendly"), False),
            spice_level=spice,
            allergen_info_known=allergen_info_known,
            allergens=allergens,
            prep_time_min=int(raw.get("prep_time_min") or 15),
            rating=float(raw.get("rating") or 4.0),
            is_available=_parse_bool(raw.get("is_available"), True),
            image_url=raw.get("image_url"),
            dataset_source=str(raw.get("dataset_source") or stats["source"]),
        )
        db.add(dish)
        seen_dish_ids.add(did)
        stats["dishes_inserted"] += 1

    db.commit()
    logger.info("Dataset import complete: %s", stats)
    return stats
