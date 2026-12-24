DIETS = ("veg", "jain", "eggetarian", "nonveg")
DIET_RANK = {"nonveg": 0, "eggetarian": 1, "veg": 2, "jain": 3}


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
    return {"diet": base_diet, "allergens": list(set(allergens))}


def check_dish(restrictions, dish):
    diet = restrictions.get("diet", "nonveg")
    allergens = set(restrictions.get("allergens", []) or [])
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
    dish_allergens = set(dish.allergens or [])
    if allergens & dish_allergens:
        return "allergen"
    return None
