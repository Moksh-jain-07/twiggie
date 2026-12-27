from app.services.guardrails import check_dish

class D:
    def __init__(self, veg_type, jain_friendly, allergens):
        self.veg_type = veg_type
        self.jain_friendly = jain_friendly
        self.allergens = allergens

def test_diets():
    d_veg = D("veg", True, [])
    d_egg = D("egg", False, [])
    d_non = D("nonveg", False, [])
    assert check_dish({"diet":"veg","allergens":[]}, d_veg) is None
    assert check_dish({"diet":"veg","allergens":[]}, d_egg) == "diet"
    assert check_dish({"diet":"jain","allergens":[]}, D("veg", False, [])) == "diet"
    assert check_dish({"diet":"jain","allergens":[]}, d_veg) is None
    assert check_dish({"diet":"eggetarian","allergens":[]}, d_egg) is None
    assert check_dish({"diet":"eggetarian","allergens":[]}, d_non) == "diet"
    assert check_dish({"diet":"nonveg","allergens":[]}, d_non) is None

def test_allergen():
    d = D("veg", True, ["peanut"])
    assert check_dish({"diet":"veg","allergens":["peanut"]}, d) == "allergen"
    assert check_dish({"diet":"veg","allergens":["dairy"]}, d) is None


def test_allergen_normalization_case_and_plural():
    d = D("veg", True, ["peanut"])
    assert check_dish({"diet": "nonveg", "allergens": ["Peanut"]}, d) == "allergen"
    assert check_dish({"diet": "nonveg", "allergens": ["peanuts"]}, d) == "allergen"
    assert check_dish({"diet": "nonveg", "allergens": [" Peanuts "]}, d) == "allergen"
