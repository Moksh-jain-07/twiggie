import re
from sqlalchemy.orm import Session
from app.models import Cart, CartItem, Dish, Restaurant, Profile
from app.services.eta import haversine_km
from app.services import guardrails


ALLERGEN_ALIASES = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "moongphali": "peanut",
    "mungfali": "peanut",
    "dairy": "dairy",
    "milk": "dairy",
    "doodh": "dairy",
    "lactose": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "egg": "egg",
    "eggs": "egg",
    "anda": "egg",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "nuts": "tree_nut",
    "nut": "tree_nut",
}


def _alias_key(value):
    return re.sub(r"[\s\-_]+", " ", value.strip().lower())


_ALIAS_LOOKUP = {_alias_key(k): v for k, v in ALLERGEN_ALIASES.items()}
_ALIAS_PATTERN = re.compile(
    r"(?<![a-z0-9])(?:"
    + "|".join(
        r"\s+".join(re.escape(part) for part in key.split())
        for key in sorted(_ALIAS_LOOKUP, key=len, reverse=True)
    )
    + r")(?![a-z0-9])",
    re.I,
)
_CONTEXT_PATTERN = re.compile(
    r"(?:\ballerg(?:y|ic)\s+to\b|\bavoid\b|\bwithout\b|\bexclude\b|"
    r"\bfree\s+(?:of|from)\b|\bbina\b|\bcan't\s+eat\b|\bcant\s+eat\b|"
    r"\bcannot\s+eat\b|\bdon't\s+eat\b|\bdont\s+eat\b|\bdo\s+not\s+eat\b|\bno\b)"
    r"\s*([^.;!?\n]+)",
    re.I,
)
_BUDGET_PATTERNS = [
    re.compile(
        r"\b(?:under|below|less\s+than|within|budget(?:\s*(?:is|of|:))?|"
        r"max(?:imum)?(?:\s*(?:is|of))?|up\s*to|upto|at\s+most)\s*"
        r"(?:₹|rs\.?|inr)?\s*(\d{1,6})\b",
        re.I,
    ),
    re.compile(r"\b(\d{1,6})\s*(?:rupees?|rs\.?|inr)?\s*(?:max(?:imum)?|budget|limit)\b", re.I),
]


def _parse_allergens(text):
    found = set()
    for match in _CONTEXT_PATTERN.finditer(text):
        for alias in _ALIAS_PATTERN.finditer(match.group(1)):
            found.add(guardrails.normalize_allergen(_ALIAS_LOOKUP[_alias_key(alias.group(0))]))
    if re.search(r"\ballerg", text, re.I):
        for alias in _ALIAS_PATTERN.finditer(text):
            found.add(guardrails.normalize_allergen(_ALIAS_LOOKUP[_alias_key(alias.group(0))]))
    return sorted(found)


def _parse_diet(text):
    t = text.lower()
    if re.search(r"\bjain\b", t):
        return "jain"
    if re.search(r"\b(?:eggetarian|eggitarian|eggs?\s+only)\b", t):
        return "eggetarian"
    cleaned = re.sub(r"\bnon[\s-]?veg\b", " ", t)
    if re.search(r"\b(?:veg|vegetarian|vegan)\b", cleaned):
        return "veg"
    return None


def _parse_budget(text):
    budget = None
    for pattern in _BUDGET_PATTERNS:
        for match in pattern.finditer(text):
            value = int(match.group(1))
            if 0 < value < 10 ** 7:
                budget = value if budget is None else min(budget, value)
    return budget


def parse_limits(text):
    text = text or ""
    return {
        "allergens": _parse_allergens(text),
        "diet": _parse_diet(text),
        "max_total": _parse_budget(text),
    }


def update_limits(db: Session, user_id: int, allergens=None, diet=None, max_total=None):
    allergen_list = guardrails.normalize_allergens(allergens or [])
    if not allergen_list and not diet and max_total is None:
        return None
    cart = get_cart(db, user_id)
    changed = False
    if allergen_list:
        merged = guardrails.normalize_allergens(list(cart.extra_allergens or []) + allergen_list)
        if merged != list(cart.extra_allergens or []):
            cart.extra_allergens = merged
            changed = True
    if diet:
        profile = db.query(Profile).filter(Profile.user_id == user_id).first()
        base_diet = (profile.diet if profile else "nonveg") or "nonveg"
        if cart.stricter_diet:
            base_diet = guardrails.stricter_diet(base_diet, cart.stricter_diet)
        tighter = guardrails.stricter_diet(base_diet, diet)
        if tighter != cart.stricter_diet:
            cart.stricter_diet = tighter
            changed = True
    if max_total is not None:
        limit = int(max_total)
        if limit > 0 and (cart.max_total is None or limit < cart.max_total):
            cart.max_total = limit
            changed = True
    if changed:
        db.commit()
        db.refresh(cart)
    return cart


def apply_chat_limits(db: Session, user_id: int, text: str):
    parsed = parse_limits(text)
    if not parsed["allergens"] and not parsed["diet"] and parsed["max_total"] is None:
        return None
    return update_limits(db, user_id, **parsed)


def get_cart(db: Session, user_id: int):
    cart = db.query(Cart).filter(Cart.user_id == user_id).first()
    if not cart:
        cart = Cart(user_id=user_id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


def _prospective_total(db, cart, dish, quantity):
    items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    total = 0
    found = False
    for ci in items:
        qty = quantity if ci.dish_id == dish.id else ci.quantity
        if ci.dish_id == dish.id:
            found = True
        if qty > 0:
            item_dish = dish if ci.dish_id == dish.id else db.get(Dish, ci.dish_id)
            if item_dish:
                total += item_dish.price * qty
    if not found and quantity > 0:
        total += dish.price * quantity
    return total


def add_item(db: Session, user_id: int, dish_id: str, quantity: int,
             diet: str | None = None, exclude: list[str] | None = None):
    try:
        quantity = int(quantity)
    except (TypeError, ValueError):
        raise ValueError("INVALID_QUANTITY")
    if quantity < 0:
        raise ValueError("INVALID_QUANTITY")
    dish = db.get(Dish, dish_id)
    if not dish:
        return None
    cart = get_cart(db, user_id)
    if cart.restaurant_id and cart.restaurant_id != dish.restaurant_id:
        raise ValueError("DIFFERENT_RESTAURANT")
    if quantity == 0:
        item = db.query(CartItem).filter(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id).first()
        if item:
            db.delete(item)
            db.commit()
        remaining = db.query(CartItem).filter(CartItem.cart_id == cart.id).count()
        if remaining == 0:
            cart.restaurant_id = None
            db.commit()
        return cart
    profile = db.query(Profile).filter(Profile.user_id == user_id).first()
    effective = guardrails.restrictions(profile, cart, diet=diet, exclude=exclude)
    reason = guardrails.check_dish(effective, dish)
    if reason == "diet":
        raise ValueError("DIET_BLOCKED")
    if reason == "allergen":
        raise ValueError("ALLERGEN_BLOCKED")
    if cart.max_total is not None:
        if _prospective_total(db, cart, dish, quantity) > cart.max_total:
            raise ValueError("BUDGET_EXCEEDED")
    if cart.restaurant_id is None:
        cart.restaurant_id = dish.restaurant_id
    item = db.query(CartItem).filter(CartItem.cart_id == cart.id, CartItem.dish_id == dish_id).first()
    if item:
        item.quantity = quantity
    else:
        item = CartItem(cart_id=cart.id, dish_id=dish_id, quantity=quantity)
        db.add(item)
    db.commit()
    db.refresh(cart)
    return cart


def view_cart(db: Session, user_id: int):
    cart = get_cart(db, user_id)
    items = db.query(CartItem).filter(CartItem.cart_id == cart.id).all()
    out = []
    total = 0
    max_prep = 0
    for ci in items:
        dish = db.get(Dish, ci.dish_id)
        out.append({"dish_id": dish.id, "name": dish.name, "price": dish.price, "quantity": ci.quantity})
        total += dish.price * ci.quantity
        if dish.prep_minutes > max_prep:
            max_prep = dish.prep_minutes
    eta = None
    if cart.restaurant_id and items:
        r = db.get(Restaurant, cart.restaurant_id)
        prof = db.query(Profile).filter(Profile.user_id == user_id).first()
        travel = 0
        if prof and prof.lat is not None:
            km = haversine_km(prof.lat, prof.lng, r.lat, r.lng)
            travel = km / 25 * 60
        eta = max_prep + travel
    return {"restaurant_id": cart.restaurant_id, "items": out, "total": total, "eta_minutes": eta}
