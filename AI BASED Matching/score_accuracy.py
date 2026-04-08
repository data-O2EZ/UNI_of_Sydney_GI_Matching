"""
Knowledge-based accuracy scorer for existing UNI→USDA matches.

For each matched pair, evaluates how well the USDA food represents
the UNI Sydney food based on food science knowledge.
"""
import re
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "app.db"

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(s: str) -> set[str]:
    return set(_TOKEN_RE.findall(s.lower()))


NOISE = {
    "the", "and", "or", "with", "without", "from", "made", "prepared",
    "recipe", "commercially", "including", "includes", "foods", "for",
    "usda", "food", "distribution", "program", "added", "vitamin",
    "enriched", "unenriched", "fortified", "brand", "not", "all",
    "type", "dry", "mix", "raw", "cooked", "boiled", "baked", "fried",
    "roasted", "steamed", "canned", "frozen", "fresh", "dried",
    "plain", "regular", "light", "low", "fat", "free", "sugar",
    "salt", "no", "added", "unsweetened", "sweetened",
}

FOOD_TYPES = {
    "bread": {"bread", "loaf", "toast", "baguette", "bagel", "roll", "bun",
              "pita", "flatbread", "focaccia", "ciabatta", "sourdough",
              "rye", "pumpernickel", "cornbread", "naan"},
    "rice": {"rice", "basmati", "jasmine", "arborio", "risotto", "pilaf",
             "biryani", "congee", "paella"},
    "pasta": {"pasta", "spaghetti", "macaroni", "noodle", "fettuccine",
              "linguine", "penne", "fusilli", "lasagne", "lasagna",
              "vermicelli", "capellini", "rigatoni", "ravioli", "gnocchi"},
    "cereal": {"cereal", "flakes", "bran", "granola", "muesli",
               "oatmeal", "porridge", "oat"},
    "cookie": {"cookie", "biscuit", "wafer", "shortbread"},
    "cake": {"cake", "muffin", "cupcake", "brownie", "sponge",
             "pound", "cheesecake", "flan", "lamington"},
    "milk": {"milk", "dairy"},
    "yogurt": {"yogurt", "yoghurt", "fromage"},
    "cheese": {"cheese", "cheddar", "mozzarella", "parmesan"},
    "juice": {"juice"},
    "fruit": {"apple", "banana", "mango", "orange", "grape", "pear",
              "peach", "plum", "berry", "strawberry", "blueberry",
              "raspberry", "cherry", "pineapple", "watermelon", "kiwi",
              "lychee", "guava", "papaya", "apricot", "fig", "date",
              "prune", "raisin", "breadfruit"},
    "vegetable": {"potato", "sweet potato", "yam", "cassava", "taro",
                  "pumpkin", "carrot", "corn", "pea", "bean",
                  "plantain", "squash", "tapioca"},
    "legume": {"lentil", "chickpea", "bean", "pea", "dal", "dhal"},
    "sugar": {"sugar", "glucose", "fructose", "sucrose", "honey",
              "syrup", "molasses", "trehalose", "maltose", "xylitol"},
    "chocolate": {"chocolate", "cocoa", "cacao"},
    "nut": {"almond", "cashew", "peanut", "pistachio", "walnut",
            "hazelnut", "pecan", "macadamia"},
    "soup": {"soup", "broth", "chowder", "bisque", "stew"},
    "cracker": {"cracker", "crispbread", "crisp"},
    "pancake": {"pancake", "waffle", "crepe"},
    "bar": {"bar"},
    "drink": {"drink", "beverage", "shake", "smoothie"},
    "formula": {"formula", "supplement", "ensure", "glucerna",
                "nutren", "jevity", "isocal"},
    "ice_cream": {"ice cream", "frozen yogurt", "gelato", "sorbet"},
    "pudding": {"pudding", "custard", "mousse", "dessert"},
}

CATEGORY_MAP = {
    "Breads": "bread",
    "Cereal Grains": "rice",
    "Pasta and Noodles": "pasta",
    "Breakfast Cereals": "cereal",
    "Cookies": "cookie",
    "Crackers": "cracker",
    "Bakery Products": "cake",
    "Dairy Products and Alternatives": "milk",
    "Fruit and Fruit Products": "fruit",
    "Vegetables": "vegetable",
    "Legumes": "legume",
    "Sugars and Syrups": "sugar",
    "Snack Foods and Confectionery": "chocolate",
    "Soups": "soup",
    "Nuts": "nut",
    "Beverages": "drink",
    "Nutrition Support Products": "formula",
    "Meal Replacement & Weight Management Products": "formula",
    "Infant Formula and Weaning Foods": "formula",
}


def detect_food_type(name: str) -> str | None:
    nl = name.lower()
    for ftype, keywords in FOOD_TYPES.items():
        for kw in keywords:
            if kw in nl:
                return ftype
    return None


def score_match(uni_name: str, usda_name: str, uni_cat: str, usda_cat: str) -> tuple[int, str]:
    """Score a UNI→USDA match. Returns (confidence 0-100, reason)."""
    uni_tokens = tokenize(uni_name) - NOISE
    usda_tokens = tokenize(usda_name) - NOISE

    if not uni_tokens or not usda_tokens:
        return (30, "Insufficient tokens to compare")

    common = uni_tokens & usda_tokens
    overlap = len(common) / max(len(uni_tokens), 1)
    jaccard = len(common) / len(uni_tokens | usda_tokens) if (uni_tokens | usda_tokens) else 0

    uni_type = detect_food_type(uni_name)
    usda_type = detect_food_type(usda_name)

    type_match = False
    type_mismatch = False
    if uni_type and usda_type:
        if uni_type == usda_type:
            type_match = True
        else:
            type_mismatch = True

    expected_type = CATEGORY_MAP.get(uni_cat or "")
    cat_aligned = expected_type and usda_type and expected_type == usda_type

    base = jaccard * 60 + overlap * 20

    if type_match:
        base += 20
    elif type_mismatch:
        base -= 25

    if cat_aligned:
        base += 10
    elif expected_type and usda_type and expected_type != usda_type:
        base -= 10

    key_uni_words = _extract_key_food_words(uni_name)
    key_usda_words = _extract_key_food_words(usda_name)
    key_overlap = key_uni_words & key_usda_words
    if key_uni_words and key_overlap:
        key_ratio = len(key_overlap) / len(key_uni_words)
        base += key_ratio * 15

    confidence = max(0, min(100, round(base)))

    reasons = []
    if type_match:
        reasons.append(f"Same food type ({uni_type})")
    elif type_mismatch:
        reasons.append(f"Type mismatch: UNI={uni_type} vs USDA={usda_type}")
    if common:
        shown = sorted(common)[:5]
        reasons.append(f"Shared: {', '.join(shown)}")
    if overlap < 0.15:
        reasons.append("Very low name overlap")
    if cat_aligned:
        reasons.append("Category aligned")

    reason = "; ".join(reasons) if reasons else "Generic match"
    return (confidence, reason)


KEY_FOOD_WORDS = {
    "apple", "apricot", "banana", "barley", "bean", "beef", "berry",
    "blueberry", "bran", "bread", "broccoli", "brown", "buckwheat",
    "butter", "cake", "carrot", "cashew", "cassava", "cereal",
    "cheese", "cherry", "chicken", "chickpea", "chocolate", "cinnamon",
    "coconut", "cookie", "corn", "cracker", "cranberry", "cream",
    "custard", "date", "egg", "fig", "flour", "fruit", "garlic",
    "ginger", "grape", "granola", "honey", "ice", "jam", "kidney",
    "lemon", "lentil", "lime", "mango", "maple", "milk", "millet",
    "molasses", "muesli", "muffin", "mushroom", "noodle", "nut",
    "oat", "oatmeal", "olive", "onion", "orange", "pancake",
    "pasta", "peach", "peanut", "pear", "pea", "pepper", "pineapple",
    "pistachio", "pizza", "plantain", "plum", "popcorn", "porridge",
    "potato", "pumpkin", "quinoa", "raisin", "raspberry", "rice",
    "roll", "rye", "salmon", "shortbread", "sorghum", "soup",
    "soy", "spaghetti", "spinach", "strawberry", "sugar", "sweet",
    "syrup", "taco", "tapioca", "taro", "toast", "tofu", "tomato",
    "tortilla", "vanilla", "waffle", "walnut", "watermelon", "wheat",
    "white", "whole", "yam", "yogurt",
}


def _extract_key_food_words(name: str) -> set[str]:
    return tokenize(name) & KEY_FOOD_WORDS


def run():
    con = sqlite3.connect(str(DB_PATH))

    existing_count = con.execute(
        "SELECT COUNT(*) FROM accuracy_reviews"
    ).fetchone()[0]

    if existing_count > 0:
        print(f"accuracy_reviews already has {existing_count} rows. Clearing and re-scoring...")
        con.execute("DELETE FROM accuracy_reviews")
        con.commit()

    matched = con.execute("""
        SELECT u.id, u.food_name, u.product_category, u.fdc_ids
        FROM uni_foods u
        WHERE u.fdc_ids IS NOT NULL AND u.fdc_ids != ''
    """).fetchall()

    usda_lookup = {}
    for row in con.execute("SELECT fdc_id, food_name, main_category FROM ready_foods").fetchall():
        usda_lookup[str(row[0])] = (row[1], row[2] or "")

    print(f"Scoring {len(matched)} matched UNI foods...")

    rows_to_insert = []
    for uni_id, uni_name, uni_cat, fdc_ids_str in matched:
        fdc_list = [f.strip() for f in fdc_ids_str.split(",") if f.strip()]
        for fdc_id in fdc_list:
            usda_name, usda_cat = usda_lookup.get(fdc_id, ("(unknown)", ""))
            confidence, reason = score_match(
                uni_name, usda_name, uni_cat or "", usda_cat
            )
            rows_to_insert.append((
                uni_id, fdc_id, uni_name, usda_name,
                uni_cat or "", usda_cat, confidence, reason, "pending"
            ))

    con.executemany("""
        INSERT OR REPLACE INTO accuracy_reviews
          (uni_id, fdc_id, uni_food_name, usda_food_name,
           uni_category, usda_category, confidence, reason, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, rows_to_insert)
    con.commit()

    print(f"Inserted {len(rows_to_insert)} accuracy reviews")

    buckets = con.execute("""
        SELECT
          CASE
            WHEN confidence >= 80 THEN 'High (80-100)'
            WHEN confidence >= 60 THEN 'Good (60-79)'
            WHEN confidence >= 40 THEN 'Questionable (40-59)'
            ELSE 'Low (0-39)'
          END AS bucket,
          COUNT(*) as cnt
        FROM accuracy_reviews
        GROUP BY bucket
        ORDER BY bucket
    """).fetchall()
    print("\n=== Confidence Distribution ===")
    for bucket, cnt in buckets:
        print(f"  {bucket}: {cnt}")

    print("\n=== Low Confidence Samples (likely wrong) ===")
    lows = con.execute("""
        SELECT uni_food_name, usda_food_name, confidence, reason
        FROM accuracy_reviews
        WHERE confidence < 40
        ORDER BY confidence ASC
        LIMIT 15
    """).fetchall()
    for uni, usda, conf, reason in lows:
        print(f"  [{conf}%] {uni[:45]} → {usda[:45]}")
        print(f"          {reason}")

    con.close()


if __name__ == "__main__":
    run()
