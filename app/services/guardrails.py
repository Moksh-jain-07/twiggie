DIETS = ("veg", "jain", "eggetarian", "nonveg")
DIET_RANK = {"nonveg": 0, "eggetarian": 1, "veg": 2, "jain": 3}


def normalize_allergen(name):
    s = str(name).strip().lower().replace("-", "_").replace(" ", "_")
    if len(s) > 3 and s.endswith("s") and not s.endswith("ss"):
        s = s[:-1]
    return s


def normalize_allergens(values):
    return sorted({normalize_allergen(v) for v in (values or []) if str(v).strip()})


def stricter_diet(base, requested):
    base = base or "nonveg"
    if DIET_RANK.get(requested, -1) > DIET_RANK.get(base, 0):
        return requested
    return base


def restrictions(profile, cart=None, diet=None, exclude=None):
    base_diet = (profile.diet if profile else "nonveg") or "nonveg"
    allergens = list((profile.allergens if profile else None) or [])
    if cart is not None:
        if cart.stricter_diet:
            base_diet = stricter_diet(base_diet, cart.stricter_diet)
        allergens += list(cart.extra_allergens or [])
    if diet:
        base_diet = stricter_diet(base_diet, diet)
    if exclude:
        allergens += list(exclude)
    return {"diet": base_diet, "allergens": normalize_allergens(allergens)}


def check_dish(restrictions, dish):
    diet = restrictions.get("diet", "nonveg")
    allergens = set(normalize_allergens(restrictions.get("allergens", [])))
    if diet == "veg":
        if dish.veg_type != "veg":
            return "diet"
    elif diet == "jain":
        if dish.veg_type != "veg" or not dish.jain_friendly:
            return "diet"
    elif diet == "eggetarian":
        if dish.veg_type not in ("veg", "egg"):
            return "diet"
    # nonveg allows all
    dish_allergens = set(normalize_allergens(dish.allergens or []))
    if allergens & dish_allergens:
        return "allergen"
    return None
