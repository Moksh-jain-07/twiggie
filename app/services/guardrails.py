DIETS = ("veg", "jain", "eggetarian", "nonveg")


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
