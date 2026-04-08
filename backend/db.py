from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Iterable, Sequence


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = WORKSPACE_ROOT / "data"

READY_XLSX = DATA_DIR / "READY_processed_sr_food.xlsx"
UNI_XLSX = DATA_DIR / "UNI_Sydney_cleaned_glycemic_index.xlsx"

DB_PATH = DATA_DIR / "app.db"

AI_MATCHES_CSV = WORKSPACE_ROOT / "AI BASED Matching" / "high_confidence.csv"


_TOKEN_RE = re.compile(r"[0-9a-zA-Z]+")

_UNI_CATEGORY_FIXES: dict[str, str] = {
    "Breastfast Cereals": "Breakfast Cereals",
    "Nutritional Support Products": "Nutrition Support Products",
    "Regional Or Traditional Foods": "Regional or Traditional Foods",
}


def normalize_category(cat: str | None) -> str | None:
    if not cat:
        return cat
    return _UNI_CATEGORY_FIXES.get(cat.strip(), cat.strip()) or None


def tokenize_query(q: str) -> list[str]:
    return [t.lower() for t in _TOKEN_RE.findall(q or "") if t.strip()]


def normalize_text(s: str) -> str:
    # Punctuation-insensitive, case-insensitive normalization.
    return " ".join(tokenize_query(s))


def fts_and_query(tokens: Sequence[str], exclude_tokens: Sequence[str] | None = None) -> str:
    # FTS5: "a b c" = a AND b AND c. Exclude is done via post-filter in API (FTS5 NOT is quirky).
    return " ".join(tokens)


def fts_phrase_query(tokens: Sequence[str]) -> str:
    if not tokens:
        return ""
    if len(tokens) == 1:
        return tokens[0]
    # Phrase (order-sensitive) query for ranking boosts.
    return '"' + " ".join(tokens) + '"'


def connect(db_path: Path = DB_PATH) -> sqlite3.Connection:
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL;")
    con.execute("PRAGMA synchronous=NORMAL;")
    con.execute("PRAGMA foreign_keys=ON;")
    return con


def _table_exists(con: sqlite3.Connection, name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table','view') AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def ensure_db(
    *,
    db_path: Path = DB_PATH,
    ready_xlsx: Path = READY_XLSX,
    uni_xlsx: Path = UNI_XLSX,
) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    rebuild = os.getenv("REBUILD_DB", "").strip() == "1"
    if rebuild and db_path.exists():
        db_path.unlink()

    con = connect(db_path)
    try:
        if _table_exists(con, "ready_foods") and _table_exists(con, "uni_foods"):
            _migrate_schema(con)
        else:
            _build_fresh(con=con, ready_xlsx=ready_xlsx, uni_xlsx=uni_xlsx)
        _ensure_ai_matches(con)
        _ensure_accuracy_reviews(con)
    finally:
        con.close()


def _build_fresh(*, con: sqlite3.Connection, ready_xlsx: Path, uni_xlsx: Path) -> None:
    con.executescript(
        """
        DROP TABLE IF EXISTS ready_foods;
        DROP TABLE IF EXISTS uni_foods;
        DROP TABLE IF EXISTS ready_foods_fts;
        DROP TABLE IF EXISTS uni_foods_fts;

        CREATE TABLE ready_foods (
          id INTEGER PRIMARY KEY,
          fdc_id TEXT NOT NULL,
          food_name TEXT NOT NULL,
          norm_name TEXT NOT NULL,
          main_category TEXT
        );
        CREATE UNIQUE INDEX idx_ready_foods_fdc_id ON ready_foods(fdc_id);
        CREATE INDEX idx_ready_foods_norm_name ON ready_foods(norm_name);

        CREATE TABLE uni_foods (
          id INTEGER PRIMARY KEY,
          excel_row INTEGER,
          food_name TEXT NOT NULL,
          norm_name TEXT NOT NULL,
          gi REAL,
          product_category TEXT,
          country TEXT,
          serving_size_g REAL,
          carbs_per_serve_g REAL,
          gl REAL,
          reference TEXT,
          sem TEXT,
          participants TEXT,
          reference_food_and_time_period TEXT,
          manufacturer TEXT,
          fdc_ids TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX idx_uni_foods_norm_name ON uni_foods(norm_name);

        CREATE VIRTUAL TABLE ready_foods_fts USING fts5(
          food_name,
          content='ready_foods',
          content_rowid='id',
          tokenize='unicode61 remove_diacritics 2'
        );

        CREATE VIRTUAL TABLE uni_foods_fts USING fts5(
          food_name,
          content='uni_foods',
          content_rowid='id',
          tokenize='unicode61 remove_diacritics 2'
        );
        """
    )

    _import_ready_processed(con, ready_xlsx)
    _import_uni_sydney(con, uni_xlsx)

    con.execute("INSERT INTO ready_foods_fts(ready_foods_fts) VALUES ('rebuild');")
    con.execute("INSERT INTO uni_foods_fts(uni_foods_fts) VALUES ('rebuild');")
    con.commit()


def _column_exists(con: sqlite3.Connection, table: str, col: str) -> bool:
    rows = con.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r["name"] == col for r in rows)


def _migrate_schema(con: sqlite3.Connection) -> None:
    # Add norm_name columns (for exact-match ranking) if missing.
    changed = False

    def try_add_column(table: str, col: str, col_def: str) -> bool:
        if not _table_exists(con, table):
            return False
        if _column_exists(con, table, col):
            return False
        try:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_def};")
            con.execute(f"UPDATE {table} SET {col} = '' WHERE {col} IS NULL;")
            return True
        except sqlite3.OperationalError as e:
            # Handles racey double-start (reloaders) or inconsistent pragma results.
            if "duplicate column name" in str(e).lower():
                return False
            raise

    if try_add_column("ready_foods", "norm_name", "TEXT"):
        changed = True
    if try_add_column("ready_foods", "main_category", "TEXT"):
        changed = True
    if try_add_column("uni_foods", "norm_name", "TEXT"):
        changed = True
    if try_add_column("uni_foods", "excel_row", "INTEGER"):
        changed = True

    # Backfill normalization.
    if _table_exists(con, "ready_foods"):
        rows = con.execute(
            "SELECT id, food_name FROM ready_foods WHERE norm_name IS NULL OR norm_name = ''"
        ).fetchall()
        if rows:
            con.executemany(
                "UPDATE ready_foods SET norm_name = ? WHERE id = ?",
                [(normalize_text(r["food_name"]), r["id"]) for r in rows],
            )
            changed = True

    if _table_exists(con, "uni_foods"):
        rows = con.execute(
            "SELECT id, food_name FROM uni_foods WHERE norm_name IS NULL OR norm_name = ''"
        ).fetchall()
        if rows:
            con.executemany(
                "UPDATE uni_foods SET norm_name = ? WHERE id = ?",
                [(normalize_text(r["food_name"]), r["id"]) for r in rows],
            )
            changed = True

    # Create indexes if missing (safe to attempt; IF NOT EXISTS supported for indexes).
    if _table_exists(con, "ready_foods"):
        con.execute("CREATE INDEX IF NOT EXISTS idx_ready_foods_norm_name ON ready_foods(norm_name);")
    if _table_exists(con, "uni_foods"):
        con.execute("CREATE INDEX IF NOT EXISTS idx_uni_foods_norm_name ON uni_foods(norm_name);")

    # Backfill excel_row from Excel (so write-back works without REBUILD_DB).
    if _table_exists(con, "uni_foods") and _column_exists(con, "uni_foods", "excel_row"):
        if _backfill_excel_row(con):
            changed = True

    # Backfill main_category for ready_foods from Excel (so SR Legacy category filter works).
    if _table_exists(con, "ready_foods") and _column_exists(con, "ready_foods", "main_category"):
        need_backfill = con.execute(
            "SELECT 1 FROM ready_foods WHERE main_category IS NULL OR main_category = '' LIMIT 1"
        ).fetchone()
        if need_backfill and _backfill_main_category(con):
            changed = True

    if _table_exists(con, "uni_foods"):
        for wrong, correct in _UNI_CATEGORY_FIXES.items():
            cur = con.execute(
                "UPDATE uni_foods SET product_category = ? WHERE product_category = ?",
                (correct, wrong),
            )
            if cur.rowcount > 0:
                changed = True

    if changed:
        con.commit()


def _backfill_excel_row(con: sqlite3.Connection) -> bool:
    """Set uni_foods.excel_row from Excel when NULL (match by food_name). Returns True if any row updated."""
    if not UNI_XLSX.exists():
        return False
    import openpyxl
    wb = openpyxl.load_workbook(UNI_XLSX, read_only=True, data_only=True)
    if "final_glycemic_index" not in wb.sheetnames:
        wb.close()
        return False
    ws = wb["final_glycemic_index"]
    headers = [c.value for c in ws[1]]
    food_name_col = next(
        (i + 1 for i, h in enumerate(headers) if h and str(h).strip().lower() == "food name"),
        None,
    )
    wb.close()
    if not food_name_col:
        return False
    # Build map: food_name -> Excel row (1-based)
    wb2 = openpyxl.load_workbook(UNI_XLSX, read_only=True, data_only=True)
    ws2 = wb2["final_glycemic_index"]
    name_to_row: dict[str, int] = {}
    for row_num, row in enumerate(ws2.iter_rows(min_row=2, max_col=food_name_col, values_only=True), start=2):
        val = row[food_name_col - 1] if row else None
        if val is not None:
            fn = str(val).strip()
            if fn and fn not in name_to_row:
                name_to_row[fn] = row_num
    wb2.close()
    # Update uni_foods where excel_row IS NULL
    rows = con.execute("SELECT id, food_name FROM uni_foods WHERE excel_row IS NULL").fetchall()
    updated = False
    for r in rows:
        excel_row = name_to_row.get((r["food_name"] or "").strip())
        if excel_row is not None:
            con.execute("UPDATE uni_foods SET excel_row = ? WHERE id = ?", (excel_row, r["id"]))
            updated = True
    return updated


def _backfill_main_category(con: sqlite3.Connection) -> bool:
    """Populate ready_foods.main_category from Excel. Returns True if any row updated."""
    if not READY_XLSX.exists():
        return False
    import pandas as pd

    df = pd.read_excel(READY_XLSX, sheet_name="READY_processed_sr_food")
    if "main_category" not in df.columns or "fdc_id" not in df.columns:
        return False

    rows: list[tuple[str, str]] = []
    for fdc_id, cat in zip(df["fdc_id"], df["main_category"]):
        if fdc_id is None or (isinstance(fdc_id, float) and pd.isna(fdc_id)):
            continue
        fdc_s = str(int(fdc_id)) if isinstance(fdc_id, (int, float)) else str(fdc_id)
        fdc_s = fdc_s.strip()
        if not fdc_s:
            continue
        cat_s = "" if _is_nan(cat) else _to_text(cat)
        rows.append((cat_s, fdc_s))

    if not rows:
        return False
    con.executemany("UPDATE ready_foods SET main_category = ? WHERE fdc_id = ?", rows)
    return True


def _import_ready_processed(con: sqlite3.Connection, ready_xlsx: Path) -> None:
    if not ready_xlsx.exists():
        raise FileNotFoundError(f"Missing ready_processed file: {ready_xlsx}")

    import pandas as pd

    df = pd.read_excel(ready_xlsx, sheet_name="READY_processed_sr_food")
    if "ing_name" not in df.columns or "fdc_id" not in df.columns:
        raise ValueError(
            "READY_processed_sr_food sheet must contain columns: ing_name, fdc_id"
        )
    main_cat = df["main_category"] if "main_category" in df.columns else [None] * len(df)

    rows: list[tuple[str, str, str, str | None]] = []
    for name, fdc_id, cat in zip(df["ing_name"].astype(str), df["fdc_id"], main_cat):
        if name is None:
            continue
        name_s = str(name).strip()
        if not name_s:
            continue
        if fdc_id is None or (isinstance(fdc_id, float) and pd.isna(fdc_id)):
            continue
        fdc_s = str(int(fdc_id)) if isinstance(fdc_id, (int, float)) else str(fdc_id)
        fdc_s = fdc_s.strip()
        if not fdc_s:
            continue
        cat_s = None if _is_nan(cat) else _to_text(cat)
        rows.append((fdc_s, name_s, normalize_text(name_s), cat_s))

    con.executemany(
        "INSERT OR IGNORE INTO ready_foods(fdc_id, food_name, norm_name, main_category) VALUES (?, ?, ?, ?)",
        rows,
    )


def _import_uni_sydney(con: sqlite3.Connection, uni_xlsx: Path) -> None:
    if not uni_xlsx.exists():
        raise FileNotFoundError(f"Missing uni_sydney file: {uni_xlsx}")

    import pandas as pd

    df = pd.read_excel(uni_xlsx, sheet_name="final_glycemic_index")
    if "Food Name" not in df.columns:
        raise ValueError("final_glycemic_index sheet must contain column: Food Name")

    def g(col: str) -> Iterable:
        return df[col] if col in df.columns else [None] * len(df)

    rows = []
    for i, (food_name, gi, pc, country, ss, carbs, gl, ref, sem, part, ref_food, manuf) in enumerate(
        zip(
            g("Food Name"),
            g("GI"),
            g("Product Category"),
            g("Country"),
            g("Serving Size (g)"),
            g("Carbs per Serve (g)"),
            g("GL"),
            g("Reference"),
            g("SEM"),
            g("Participants (type and number)"),
            g("Reference food and time period"),
            g("Manufacturer"),
        )
    ):
        fn = "" if food_name is None else str(food_name).strip()
        if not fn:
            continue
        excel_row = i + 2  # 1-based Excel row (row 1 = header)
        rows.append(
            (
                excel_row,
                fn,
                normalize_text(fn),
                None if _is_nan(gi) else gi,
                normalize_category(None if _is_nan(pc) else _to_text(pc)),
                None if _is_nan(country) else _to_text(country),
                None if _is_nan(ss) else ss,
                None if _is_nan(carbs) else carbs,
                None if _is_nan(gl) else gl,
                None if _is_nan(ref) else _to_text(ref),
                None if _is_nan(sem) else _to_text(sem),
                None if _is_nan(part) else _to_text(part),
                None if _is_nan(ref_food) else _to_text(ref_food),
                None if _is_nan(manuf) else _to_text(manuf),
            )
        )

    con.executemany(
        """
        INSERT INTO uni_foods(
          excel_row, food_name, norm_name, gi, product_category, country,
          serving_size_g, carbs_per_serve_g, gl,
          reference, sem, participants, reference_food_and_time_period, manufacturer
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


def _is_nan(v) -> bool:
    try:
        import pandas as pd

        return v is None or (isinstance(v, float) and pd.isna(v))
    except Exception:
        return v is None


def _to_text(v) -> str:
    return "" if v is None else str(v).strip()


def _ensure_ai_matches(con: sqlite3.Connection) -> None:
    """Create ai_matches table and load CSV if not yet present."""
    if not _table_exists(con, "ai_matches"):
        con.execute(
            """
            CREATE TABLE ai_matches (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              uni_id INTEGER NOT NULL,
              uni_food_name TEXT NOT NULL,
              uni_category TEXT,
              rank INTEGER,
              score REAL,
              fdc_id TEXT,
              usda_food_name TEXT,
              usda_category TEXT,
              common_tokens TEXT,
              status TEXT NOT NULL DEFAULT 'pending'
            )
            """
        )
        con.execute("CREATE INDEX idx_ai_matches_uni_id ON ai_matches(uni_id)")
        con.execute("CREATE INDEX idx_ai_matches_status ON ai_matches(status)")
        _load_ai_csv(con)
        con.commit()
    elif con.execute("SELECT COUNT(*) FROM ai_matches").fetchone()[0] == 0:
        _load_ai_csv(con)
        con.commit()


def _load_ai_csv(con: sqlite3.Connection) -> None:
    import csv as csv_mod

    csv_path = AI_MATCHES_CSV
    if not csv_path.exists():
        return
    with open(csv_path, encoding="utf-8") as f:
        reader = csv_mod.DictReader(f)
        rows = []
        for r in reader:
            fdc_id = (r.get("fdc_id") or "").strip()
            if not fdc_id:
                continue
            rows.append((
                int(r["uni_id"]),
                r.get("uni_food_name", ""),
                r.get("uni_category", ""),
                int(r["rank"]) if r.get("rank") else None,
                float(r["score"]) if r.get("score") else None,
                fdc_id,
                r.get("usda_food_name", ""),
                r.get("usda_category", ""),
                r.get("common_tokens", ""),
                "pending",
            ))
        con.executemany(
            """
            INSERT INTO ai_matches
              (uni_id, uni_food_name, uni_category, rank, score,
               fdc_id, usda_food_name, usda_category, common_tokens, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )


def _ensure_accuracy_reviews(con: sqlite3.Connection) -> None:
    """Create accuracy_reviews table for tracking match accuracy audits."""
    if not _table_exists(con, "accuracy_reviews"):
        con.execute(
            """
            CREATE TABLE accuracy_reviews (
              id INTEGER PRIMARY KEY AUTOINCREMENT,
              uni_id INTEGER NOT NULL,
              fdc_id TEXT NOT NULL,
              uni_food_name TEXT NOT NULL,
              usda_food_name TEXT NOT NULL,
              uni_category TEXT,
              usda_category TEXT,
              confidence INTEGER NOT NULL DEFAULT 50,
              reason TEXT,
              status TEXT NOT NULL DEFAULT 'pending',
              UNIQUE(uni_id, fdc_id)
            )
            """
        )
        con.execute("CREATE INDEX idx_acc_rev_uni ON accuracy_reviews(uni_id)")
        con.execute("CREATE INDEX idx_acc_rev_status ON accuracy_reviews(status)")
        con.execute("CREATE INDEX idx_acc_rev_conf ON accuracy_reviews(confidence)")
        con.commit()


def parse_fdc_ids(s: str) -> set[str]:
    if not s:
        return set()
    out: set[str] = set()
    for part in s.split(","):
        p = part.strip()
        if p:
            out.add(p)
    return out


def format_fdc_ids(ids: Iterable[str]) -> str:
    cleaned = []
    for v in ids:
        s = str(v).strip()
        if s:
            cleaned.append(s)
    # Keep stable ordering; numeric sort when possible.
    def key(x: str):
        return (0, int(x)) if x.isdigit() else (1, x.lower())

    return ", ".join(sorted(set(cleaned), key=key))
