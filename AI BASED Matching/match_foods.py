"""
AI-based matching: find USDA SR Legacy (ready_foods) candidates for
unmatched UNI Sydney foods using multi-signal text similarity.

Outputs:
  - matched_suggestions.csv   – every UNI food with its top USDA candidates
  - high_confidence.csv       – only matches scoring >= 0.45
  - summary.txt               – run statistics
"""

from __future__ import annotations

import csv
import re
import sqlite3
from collections import defaultdict
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
DB_PATH = SCRIPT_DIR.parent / "data" / "app.db"
OUTPUT_DIR = SCRIPT_DIR

# ── Noise removal ──────────────────────────────────────────────────────────

_PREP_WORDS = frozenset(
    """
    prepared boiled cooked baked fried roasted steamed heated grilled toasted
    soaked frozen canned dried raw fresh sliced diced chopped mashed pureed
    peeled blanched simmered sauteed poached braised stewed fermented
    overnight reheated cooled chilled thawed reconstituted dissolved
    consumed eaten served added instant homemade commercial
    """.split()
)

_TIME_WORDS = frozenset(
    """
    min sec minutes seconds hour hours hr hrs
    """.split()
)

_FILLER_WORDS = frozenset(
    """
    with without from made using containing for in on at of and or the a an
    to by as per each into from about than then also its after before
    until during between through
    """.split()
)

_UNIT_WORDS = frozenset(
    """
    g mg kg ml l oz lb cup tbsp tsp
    """.split()
)

_TOKEN_RE = re.compile(r"[a-zA-Z]{2,}")
_NUM_RE = re.compile(r"^\d+$")

# Map UNI categories → likely USDA categories for scoring bonuses
_CATEGORY_MAP: dict[str, list[str]] = {
    "Bakery Products": ["Baked Products", "Cereal Grains and Pasta", "Snacks"],
    "Beverages": ["Beverages"],
    "Breads": ["Baked Products", "Cereal Grains and Pasta"],
    "Breakfast Cereals": ["Breakfast Cereals", "Cereal Grains and Pasta"],
    "Cereal Grains": ["Cereal Grains and Pasta", "Breakfast Cereals"],
    "Cookies": ["Baked Products", "Snacks", "Sweets"],
    "Crackers": ["Baked Products", "Snacks"],
    "Dairy Products and Alternatives": ["Dairy and Egg Products"],
    "Fruit and Fruit Products": ["Fruits & Fruit Products", "Beverages"],
    "Infant Formula and Weaning Foods": ["Baby Foods", "Cereal Grains and Pasta"],
    "Legumes": ["Legumes and Legume Products", "Vegetables"],
    "Meal Replacement & Weight Management Products": ["Meals, Entrees, and Side Dishes"],
    "Nutrition Support Products": ["Meals, Entrees, and Side Dishes", "Beverages"],
    "Nuts": ["Nut and Seed Products"],
    "Pasta and Noodles": ["Cereal Grains and Pasta", "Meals, Entrees, and Side Dishes"],
    "Regional or Traditional Foods": [],  # too diverse — no bonus
    "Snack Foods and Confectionery": ["Snacks", "Sweets", "Baked Products"],
    "Soups": ["Soups, Sauces, and Gravies"],
    "Sugars and Syrups": ["Sweets"],
    "Vegetables": ["Vegetables", "Legumes and Legume Products"],
}


def extract_food_tokens(name: str) -> list[str]:
    """Pull out meaningful food tokens, lowercased, noise removed."""
    s = name.lower()
    # Strip brand hints in parentheses that contain commas or ™/®
    s = re.sub(r"\([^)]*(?:™|®|,)[^)]*\)", " ", s)
    s = re.sub(r"[™®#*°]", " ", s)
    s = re.sub(r"\d+(\.\d+)?%", " ", s)  # percentages

    tokens = _TOKEN_RE.findall(s)
    out: list[str] = []
    for t in tokens:
        tl = t.lower()
        if tl in _PREP_WORDS or tl in _TIME_WORDS or tl in _FILLER_WORDS or tl in _UNIT_WORDS:
            continue
        if _NUM_RE.match(tl):
            continue
        if len(tl) < 3:
            continue
        out.append(tl)
    return out


def token_set(name: str) -> set[str]:
    return set(extract_food_tokens(name))


# ── Scoring ────────────────────────────────────────────────────────────────

def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def overlap_ratio(query: set[str], candidate: set[str]) -> float:
    """What fraction of query tokens appear in candidate."""
    if not query:
        return 0.0
    return len(query & candidate) / len(query)


def score_match(
    uni_tokens: set[str],
    usda_tokens: set[str],
    uni_category: str | None,
    usda_category: str | None,
) -> float:
    j = jaccard(uni_tokens, usda_tokens)
    ovr = overlap_ratio(uni_tokens, usda_tokens)
    base = 0.5 * j + 0.5 * ovr

    # Category bonus
    cat_bonus = 0.0
    if uni_category and usda_category:
        mapped = _CATEGORY_MAP.get(uni_category, [])
        if usda_category in mapped:
            cat_bonus = 0.08

    # Penalty for very short overlap
    common = len(uni_tokens & usda_tokens)
    if common == 0:
        return 0.0
    if common == 1 and len(uni_tokens) > 3:
        base *= 0.5

    return min(base + cat_bonus, 1.0)


# ── Main matching ──────────────────────────────────────────────────────────

def load_usda(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute(
        "SELECT fdc_id, food_name, main_category FROM ready_foods"
    ).fetchall()
    out = []
    for r in rows:
        ts = token_set(r[1] or "")
        if ts:
            out.append({
                "fdc_id": str(r[0]),
                "food_name": r[1],
                "category": r[2],
                "tokens": ts,
            })
    return out


def load_unmatched_uni(con: sqlite3.Connection) -> list[dict]:
    rows = con.execute(
        """
        SELECT id, food_name, product_category
        FROM uni_foods
        WHERE fdc_ids IS NULL OR fdc_ids = ''
        ORDER BY product_category, food_name
        """
    ).fetchall()
    out = []
    for r in rows:
        ts = token_set(r[1] or "")
        out.append({
            "id": r[0],
            "food_name": r[1],
            "category": r[2],
            "tokens": ts,
        })
    return out


def build_inverted_index(usda_foods: list[dict]) -> dict[str, list[int]]:
    """Token → list of usda_foods indices, for fast candidate retrieval."""
    idx: dict[str, list[int]] = defaultdict(list)
    for i, f in enumerate(usda_foods):
        for t in f["tokens"]:
            idx[t].append(i)
    return idx


def find_matches(
    uni_food: dict,
    usda_foods: list[dict],
    inv_index: dict[str, list[int]],
    top_n: int = 5,
    min_score: float = 0.15,
) -> list[dict]:
    uni_tokens = uni_food["tokens"]
    if not uni_tokens:
        return []

    # Gather candidate indices via inverted index
    candidate_indices: set[int] = set()
    for t in uni_tokens:
        candidate_indices.update(inv_index.get(t, []))

    scored = []
    for ci in candidate_indices:
        usda = usda_foods[ci]
        s = score_match(uni_tokens, usda["tokens"], uni_food["category"], usda["category"])
        if s >= min_score:
            scored.append((s, ci))

    scored.sort(key=lambda x: -x[0])
    results = []
    for s, ci in scored[:top_n]:
        usda = usda_foods[ci]
        results.append({
            "fdc_id": usda["fdc_id"],
            "usda_food_name": usda["food_name"],
            "usda_category": usda["category"],
            "score": round(s, 4),
            "common_tokens": ", ".join(sorted(uni_tokens & usda["tokens"])),
        })
    return results


def run():
    print("Connecting to database...")
    con = sqlite3.connect(str(DB_PATH))

    print("Loading USDA foods...")
    usda_foods = load_usda(con)
    print(f"  {len(usda_foods)} USDA foods loaded")

    print("Building inverted index...")
    inv_index = build_inverted_index(usda_foods)
    print(f"  {len(inv_index)} unique tokens indexed")

    print("Loading unmatched UNI Sydney foods...")
    uni_foods = load_unmatched_uni(con)
    print(f"  {len(uni_foods)} unmatched foods to process")

    con.close()

    # ── Match ──
    all_rows: list[dict] = []
    high_conf_rows: list[dict] = []
    no_match_count = 0
    match_count = 0
    category_stats: dict[str, dict] = defaultdict(lambda: {"total": 0, "matched": 0})

    print("\nMatching...")
    for i, uni in enumerate(uni_foods, 1):
        if i % 200 == 0:
            print(f"  processed {i}/{len(uni_foods)}...")

        cat = uni["category"] or "(No category)"
        category_stats[cat]["total"] += 1
        matches = find_matches(uni, usda_foods, inv_index, top_n=5, min_score=0.15)

        if matches:
            match_count += 1
            category_stats[cat]["matched"] += 1

        for rank, m in enumerate(matches, 1):
            row = {
                "uni_id": uni["id"],
                "uni_food_name": uni["food_name"],
                "uni_category": cat,
                "rank": rank,
                "score": m["score"],
                "fdc_id": m["fdc_id"],
                "usda_food_name": m["usda_food_name"],
                "usda_category": m["usda_category"],
                "common_tokens": m["common_tokens"],
            }
            all_rows.append(row)
            if m["score"] >= 0.45:
                high_conf_rows.append(row)

        if not matches:
            no_match_count += 1
            all_rows.append({
                "uni_id": uni["id"],
                "uni_food_name": uni["food_name"],
                "uni_category": cat,
                "rank": "",
                "score": "",
                "fdc_id": "",
                "usda_food_name": "(no match found)",
                "usda_category": "",
                "common_tokens": "",
            })

    # ── Write CSV ──
    fields = [
        "uni_id", "uni_food_name", "uni_category", "rank", "score",
        "fdc_id", "usda_food_name", "usda_category", "common_tokens",
    ]

    all_csv = OUTPUT_DIR / "matched_suggestions.csv"
    with open(all_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(all_rows)
    print(f"\nWrote {len(all_rows)} rows -> {all_csv.name}")

    high_csv = OUTPUT_DIR / "high_confidence.csv"
    with open(high_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(high_conf_rows)
    print(f"Wrote {len(high_conf_rows)} rows -> {high_csv.name}")

    # ── Summary ──
    summary_lines = [
        "AI-Based Matching Summary",
        "=" * 50,
        f"Total unmatched UNI foods:       {len(uni_foods)}",
        f"Foods with >= 1 USDA candidate:  {match_count}",
        f"Foods with no candidates:        {no_match_count}",
        f"Total suggestion rows:           {len(all_rows)}",
        f"High-confidence rows (>= 0.45):  {len(high_conf_rows)}",
        "",
        "Category Breakdown",
        "-" * 50,
    ]
    for cat in sorted(category_stats):
        s = category_stats[cat]
        pct = round(s["matched"] / s["total"] * 100, 1) if s["total"] > 0 else 0
        summary_lines.append(f"  {cat:45s}  {s['matched']:4d} / {s['total']:4d}  ({pct}%)")

    summary_lines += [
        "",
        "Output Files",
        "-" * 50,
        "  matched_suggestions.csv  – all UNI foods with up to 5 USDA candidates each",
        "  high_confidence.csv      – only matches scoring >= 0.45",
        "",
        "Score Interpretation",
        "-" * 50,
        "  >= 0.60  Very strong match (shared core food terms)",
        "  >= 0.45  Good match (likely correct, worth reviewing)",
        "  >= 0.30  Moderate match (partial overlap, needs verification)",
        "  >= 0.15  Weak match (only a few shared tokens)",
    ]

    summary_txt = OUTPUT_DIR / "summary.txt"
    summary_text = "\n".join(summary_lines)
    with open(summary_txt, "w", encoding="utf-8") as f:
        f.write(summary_text)
    print(f"\n{summary_text}")


if __name__ == "__main__":
    run()
