from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .db import (
    DB_PATH,
    UNI_XLSX,
    connect,
    ensure_db,
    fts_and_query,
    format_fdc_ids,
    normalize_text,
    parse_fdc_ids,
    tokenize_query,
)
from .excel_io import write_fdc_ids_to_excel


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = WORKSPACE_ROOT / "frontend"

app = FastAPI(title="Food Search + Uni Sydney Verifier")


@app.on_event("startup")
def _startup() -> None:
    ensure_db()


@app.get("/")
def index() -> FileResponse:
    fp = FRONTEND_DIR / "index.html"
    if not fp.exists():
        raise HTTPException(status_code=500, detail="Missing frontend/index.html")
    return FileResponse(fp)


app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


class SearchResponse(BaseModel):
    items: list[dict[str, Any]]
    limit: int
    offset: int
    count: int


@app.get("/api/search/ready", response_model=SearchResponse)
def search_ready(
    q: str = "",
    exclude: str | None = None,
    main_category: str | None = None,
    exclude_category: str | None = None,
    limit: int = 200,
    offset: int = 0,
) -> SearchResponse:
    tokens = tokenize_query(q)
    if not tokens:
        return SearchResponse(items=[], limit=limit, offset=offset, count=0)

    limit = max(1, min(int(limit), 1000))
    offset = max(0, int(offset))
    exclude_tokens = tokenize_query(exclude or "")
    fetch_limit = min(limit * 5, 2000) if exclude_tokens else limit
    match = fts_and_query(tokens)
    norm_q = normalize_text(q)

    def _exclude_filter(row: dict) -> bool:
        if not exclude_tokens:
            return True
        norm = (row.get("norm_name") or "").lower()
        return not any(ex in norm for ex in exclude_tokens)

    mc = (main_category or "").strip() or None
    exc_cat = (exclude_category or "").strip() or None

    with connect(DB_PATH) as con:
        cat_clause = ""
        cat_params: list[Any] = []
        if mc:
            cat_clause = " AND r.main_category = ?"
            cat_params.append(mc)
        if exc_cat:
            cat_clause += " AND (r.main_category IS NULL OR r.main_category != ?)"
            cat_params.append(exc_cat)

        params: list[Any] = [norm_q, norm_q, match] + cat_params + [fetch_limit, offset]
        rows = con.execute(
            """
            SELECT
              r.id, r.fdc_id, r.food_name, r.main_category, r.norm_name,
              (r.norm_name = ?) AS exact_hit,
              (instr(r.norm_name, ?) > 0) AS phrase_hit
            FROM ready_foods_fts f
            JOIN ready_foods r ON r.id = f.rowid
            WHERE ready_foods_fts MATCH ?""" + cat_clause + """
            ORDER BY exact_hit DESC, phrase_hit DESC, bm25(ready_foods_fts)
            LIMIT ? OFFSET ?
            """,
            params,
        ).fetchall()
        count_params: list[Any] = [match] + cat_params
        count_row = con.execute(
            "SELECT COUNT(*) AS c FROM ready_foods_fts f "
            "JOIN ready_foods r ON r.id = f.rowid WHERE ready_foods_fts MATCH ?" + cat_clause,
            count_params,
        ).fetchone()
        count = int(count_row["c"]) if count_row else 0

    items_raw = [
        {k: v for k, v in dict(r).items() if k not in ("exact_hit", "phrase_hit")}
        for r in rows
    ]
    if exclude_tokens:
        items_raw = [row for row in items_raw if _exclude_filter(row)]
        count = len(items_raw)
    items = [{k: v for k, v in row.items() if k != "norm_name"} for row in items_raw[:limit]]
    return SearchResponse(items=items, limit=limit, offset=offset, count=count)


@app.get("/api/search/uni", response_model=SearchResponse)
def search_uni(
    q: str = "",
    exclude: str | None = None,
    product_category: str | None = None,
    country: str | None = None,
    exclude_category: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> SearchResponse:
    tokens = tokenize_query(q)
    if not tokens:
        return SearchResponse(items=[], limit=limit, offset=offset, count=0)

    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))
    exclude_tokens = tokenize_query(exclude or "")
    fetch_limit = min(limit * 5, 1000) if exclude_tokens else limit

    match = fts_and_query(tokens)
    norm_q = normalize_text(q)
    pc = (product_category or "").strip() or None
    co = (country or "").strip() or None
    exc_cat = (exclude_category or "").strip() or None

    def _uni_exclude_filter(row: dict) -> bool:
        if not exclude_tokens:
            return True
        norm = (row.get("norm_name") or "").lower()
        return not any(ex in norm for ex in exclude_tokens)

    with connect(DB_PATH) as con:
        extra_clause = ""
        filter_params: list[Any] = []
        if pc:
            extra_clause += " AND u.product_category = ?"
            filter_params.append(pc)
        if co:
            extra_clause += " AND u.country = ?"
            filter_params.append(co)
        if exc_cat:
            extra_clause += " AND (u.product_category IS NULL OR u.product_category != ?)"
            filter_params.append(exc_cat)

        if extra_clause:
            params: list[Any] = [norm_q, norm_q, match] + filter_params + [fetch_limit, offset]
            rows = con.execute(
                """
                SELECT
                  u.id, u.food_name, u.gi, u.product_category, u.country,
                  u.serving_size_g, u.carbs_per_serve_g, u.gl,
                  u.fdc_ids, u.norm_name,
                  (u.norm_name = ?) AS exact_hit,
                  (instr(u.norm_name, ?) > 0) AS phrase_hit
                FROM uni_foods_fts f
                JOIN uni_foods u ON u.id = f.rowid
                WHERE uni_foods_fts MATCH ?""" + extra_clause + """
                ORDER BY exact_hit DESC, phrase_hit DESC, bm25(uni_foods_fts)
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
            count_row = con.execute(
                "SELECT COUNT(*) AS c FROM uni_foods_fts f "
                "JOIN uni_foods u ON u.id = f.rowid WHERE uni_foods_fts MATCH ?" + extra_clause,
                [match] + filter_params,
            ).fetchone()
        else:
            rows = con.execute(
                """
                SELECT
                  u.id, u.food_name, u.gi, u.product_category, u.country,
                  u.serving_size_g, u.carbs_per_serve_g, u.gl,
                  u.fdc_ids, u.norm_name,
                  (u.norm_name = ?) AS exact_hit,
                  (instr(u.norm_name, ?) > 0) AS phrase_hit
                FROM uni_foods_fts f
                JOIN uni_foods u ON u.id = f.rowid
                WHERE uni_foods_fts MATCH ?
                ORDER BY exact_hit DESC, phrase_hit DESC, bm25(uni_foods_fts)
                LIMIT ? OFFSET ?
                """,
                (norm_q, norm_q, match, fetch_limit, offset),
            ).fetchall()
            count_row = con.execute(
                "SELECT COUNT(*) AS c FROM uni_foods_fts WHERE uni_foods_fts MATCH ?",
                (match,),
            ).fetchone()
        count = int(count_row["c"]) if count_row else 0

    items_raw = [
        {k: v for k, v in dict(r).items() if k not in ("exact_hit", "phrase_hit")}
        for r in rows
    ]
    if exclude_tokens:
        items_raw = [row for row in items_raw if _uni_exclude_filter(row)]
        count = len(items_raw)
    items = [{k: v for k, v in row.items() if k != "norm_name"} for row in items_raw[:limit]]
    return SearchResponse(items=items, limit=limit, offset=offset, count=count)


class AppendFdcIdsBody(BaseModel):
    fdc_ids: list[str] = Field(default_factory=list)


@app.post("/api/uni/{uni_id}/append_fdc_ids")
def append_fdc_ids(uni_id: int, body: AppendFdcIdsBody) -> dict[str, Any]:
    cleaned = [str(x).strip() for x in (body.fdc_ids or []) if str(x).strip()]
    if not cleaned:
        raise HTTPException(status_code=400, detail="No fdc_ids provided")

    with connect(DB_PATH) as con:
        row = con.execute(
            "SELECT id, fdc_ids FROM uni_foods WHERE id = ?",
            (int(uni_id),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="uni_foods row not found")

        existing = parse_fdc_ids(row["fdc_ids"] or "")
        merged = existing.union(cleaned)
        new_value = format_fdc_ids(merged)

        con.execute(
            "UPDATE uni_foods SET fdc_ids = ? WHERE id = ?",
            (new_value, int(uni_id)),
        )
        con.commit()

    return {"id": int(uni_id), "fdc_ids": new_value, "added": len(merged) - len(existing)}


class AppendFdcIdsBatchBody(BaseModel):
    uni_ids: list[int] = Field(default_factory=list)
    fdc_ids: list[str] = Field(default_factory=list)


@app.post("/api/uni/append_fdc_ids_batch")
def append_fdc_ids_batch(body: AppendFdcIdsBatchBody) -> dict[str, Any]:
    uni_ids = sorted({int(x) for x in (body.uni_ids or [])})
    fdc_ids = [str(x).strip() for x in (body.fdc_ids or []) if str(x).strip()]

    if not uni_ids:
        raise HTTPException(status_code=400, detail="No uni_ids provided")
    if not fdc_ids:
        raise HTTPException(status_code=400, detail="No fdc_ids provided")

    results: list[dict[str, Any]] = []
    with connect(DB_PATH) as con:
        for uni_id in uni_ids:
            row = con.execute(
                "SELECT id, fdc_ids FROM uni_foods WHERE id = ?",
                (int(uni_id),),
            ).fetchone()
            if not row:
                results.append(
                    {"id": int(uni_id), "ok": False, "error": "uni_foods row not found"}
                )
                continue

            existing = parse_fdc_ids(row["fdc_ids"] or "")
            merged = existing.union(fdc_ids)
            new_value = format_fdc_ids(merged)
            added = len(merged) - len(existing)

            con.execute(
                "UPDATE uni_foods SET fdc_ids = ? WHERE id = ?",
                (new_value, int(uni_id)),
            )
            results.append(
                {"id": int(uni_id), "ok": True, "added": added, "fdc_ids": new_value}
            )
        con.commit()

    # Write fdc_id column to the Uni Sydney Excel file
    uni_id_to_fdc_ids = {r["id"]: r["fdc_ids"] for r in results if r.get("ok") and "fdc_ids" in r}
    if uni_id_to_fdc_ids:
        try:
            write_fdc_ids_to_excel(uni_id_to_fdc_ids)
        except Exception as e:
            # Don't fail the request; DB is updated
            return {
                "updated_rows": len(uni_id_to_fdc_ids),
                "total_added": sum(int(r.get("added") or 0) for r in results if r.get("ok")),
                "results": results,
                "excel_error": str(e),
            }

    updated = sum(1 for r in results if r.get("ok"))
    total_added = sum(int(r.get("added") or 0) for r in results if r.get("ok"))
    return {"updated_rows": updated, "total_added": total_added, "results": results}


@app.get("/api/uni/updated")
def get_uni_updated(
    q: str = "",
    product_category: str = "",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List Uni Sydney rows that have fdc_ids populated (where fdc_id was updated)."""
    limit = max(1, min(int(limit), 1000))
    offset = max(0, int(offset))
    category = (product_category or "").strip()
    with connect(DB_PATH) as con:
        if q:
            tokens = tokenize_query(q)
            if not tokens:
                return {"items": [], "count": 0, "limit": limit, "offset": offset}
            match = fts_and_query(tokens)
            category_clause = " AND u.product_category = ?" if category else ""
            category_params: list[Any] = [category] if category else []
            rows = con.execute(
                """
                SELECT u.id, u.food_name, u.gi, u.product_category, u.country, u.fdc_ids
                FROM uni_foods_fts f
                JOIN uni_foods u ON u.id = f.rowid
                WHERE uni_foods_fts MATCH ? AND u.fdc_ids != '' AND u.fdc_ids IS NOT NULL""" + category_clause + """
                ORDER BY u.food_name
                LIMIT ? OFFSET ?
                """,
                [match] + category_params + [limit, offset],
            ).fetchall()
            count_row = con.execute(
                """
                SELECT COUNT(*) AS c FROM uni_foods_fts f
                JOIN uni_foods u ON u.id = f.rowid
                WHERE uni_foods_fts MATCH ? AND u.fdc_ids != '' AND u.fdc_ids IS NOT NULL""" + category_clause + """
                """,
                [match] + category_params,
            ).fetchone()
        else:
            category_clause = " AND product_category = ?" if category else ""
            category_params: list[Any] = [category] if category else []
            rows = con.execute(
                """
                SELECT id, food_name, gi, product_category, country, fdc_ids
                FROM uni_foods
                WHERE fdc_ids != '' AND fdc_ids IS NOT NULL""" + category_clause + """
                ORDER BY food_name
                LIMIT ? OFFSET ?
                """,
                category_params + [limit, offset],
            ).fetchall()
            count_row = con.execute(
                "SELECT COUNT(*) AS c FROM uni_foods WHERE fdc_ids != '' AND fdc_ids IS NOT NULL" + category_clause,
                category_params,
            ).fetchone()
        count = int(count_row["c"]) if count_row else 0
    return {
        "items": [dict(r) for r in rows],
        "count": count,
        "limit": limit,
        "offset": offset,
    }


def _split_fdc_ids_ordered(s: str) -> list[str]:
    if not s:
        return []
    return [p.strip() for p in s.split(",") if p and p.strip()]


@app.get("/api/uni/updated_with_usda")
def get_uni_updated_with_usda(
    q: str = "",
    product_category: str = "",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List updated Uni rows with USDA food_name for each fdc_id."""
    limit = max(1, min(int(limit), 1000))
    offset = max(0, int(offset))
    qv = (q or "").strip()
    q_like = f"%{qv.lower()}%" if qv else None
    category = (product_category or "").strip()

    with connect(DB_PATH) as con:
        if q_like:
            category_clause = " AND product_category = ?" if category else ""
            category_params: list[Any] = [category] if category else []
            rows = con.execute(
                """
                SELECT id, food_name, gi, product_category, country, fdc_ids
                FROM uni_foods
                WHERE fdc_ids != '' AND fdc_ids IS NOT NULL
                  AND (
                    lower(food_name) LIKE ?
                    OR lower(COALESCE(product_category, '')) LIKE ?
                    OR lower(COALESCE(country, '')) LIKE ?
                    OR lower(fdc_ids) LIKE ?
                  )""" + category_clause + """
                ORDER BY food_name
                LIMIT ? OFFSET ?
                """,
                [q_like, q_like, q_like, q_like] + category_params + [limit, offset],
            ).fetchall()
            count_row = con.execute(
                """
                SELECT COUNT(*) AS c
                FROM uni_foods
                WHERE fdc_ids != '' AND fdc_ids IS NOT NULL
                  AND (
                    lower(food_name) LIKE ?
                    OR lower(COALESCE(product_category, '')) LIKE ?
                    OR lower(COALESCE(country, '')) LIKE ?
                    OR lower(fdc_ids) LIKE ?
                  )""" + category_clause + """
                """,
                [q_like, q_like, q_like, q_like] + category_params,
            ).fetchone()
        else:
            category_clause = " AND product_category = ?" if category else ""
            category_params: list[Any] = [category] if category else []
            rows = con.execute(
                """
                SELECT id, food_name, gi, product_category, country, fdc_ids
                FROM uni_foods
                WHERE fdc_ids != '' AND fdc_ids IS NOT NULL""" + category_clause + """
                ORDER BY food_name
                LIMIT ? OFFSET ?
                """,
                category_params + [limit, offset],
            ).fetchall()
            count_row = con.execute(
                "SELECT COUNT(*) AS c FROM uni_foods WHERE fdc_ids != '' AND fdc_ids IS NOT NULL" + category_clause,
                category_params,
            ).fetchone()

        count = int(count_row["c"]) if count_row else 0
        uni_items = [dict(r) for r in rows]

        all_fdc_ids: set[str] = set()
        for row in uni_items:
            all_fdc_ids.update(_split_fdc_ids_ordered(row.get("fdc_ids") or ""))

        ready_lookup: dict[str, str] = {}
        if all_fdc_ids:
            placeholders = ",".join("?" for _ in all_fdc_ids)
            ready_rows = con.execute(
                f"SELECT fdc_id, food_name FROM ready_foods WHERE CAST(fdc_id AS TEXT) IN ({placeholders})",
                tuple(all_fdc_ids),
            ).fetchall()
            ready_lookup = {str(r["fdc_id"]): r["food_name"] or "" for r in ready_rows}

    for row in uni_items:
        ordered_ids = _split_fdc_ids_ordered(row.get("fdc_ids") or "")
        row["usda_items"] = [
            {
                "fdc_id": fid,
                "food_name": ready_lookup.get(fid) or "(No USDA match found)",
            }
            for fid in ordered_ids
        ]

    return {
        "items": uni_items,
        "count": count,
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/export/uni")
def export_uni_excel() -> FileResponse:
    """Download the Uni Sydney Excel file (includes fdc_id column after saves)."""
    if not UNI_XLSX.exists():
        raise HTTPException(status_code=404, detail="Uni Sydney file not found")
    return FileResponse(
        path=str(UNI_XLSX),
        filename=UNI_XLSX.name,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.get("/api/uni/category_progress")
def get_uni_category_progress() -> dict[str, Any]:
    """Per-category progress: total rows, rows with fdc_ids (done), rows without (left)."""
    with connect(DB_PATH) as con:
        rows = con.execute(
            """
            SELECT
              COALESCE(product_category, '(No category)') AS category,
              COUNT(*) AS total,
              SUM(CASE WHEN fdc_ids IS NOT NULL AND fdc_ids != '' THEN 1 ELSE 0 END) AS done,
              SUM(CASE WHEN fdc_ids IS NULL OR fdc_ids = '' THEN 1 ELSE 0 END) AS left_count
            FROM uni_foods
            GROUP BY COALESCE(product_category, '(No category)')
            ORDER BY product_category
            """
        ).fetchall()
    categories = []
    grand_total = 0
    grand_done = 0
    for r in rows:
        total = int(r["total"])
        done = int(r["done"])
        left = int(r["left_count"])
        pct_done = round(done / total * 100, 2) if total > 0 else 0
        pct_left = round(left / total * 100, 2) if total > 0 else 0
        grand_total += total
        grand_done += done
        categories.append({
            "category": r["category"],
            "total": total,
            "done": done,
            "left": left,
            "pct_done": pct_done,
            "pct_left": pct_left,
        })
    grand_left = grand_total - grand_done
    return {
        "categories": categories,
        "summary": {
            "total": grand_total,
            "done": grand_done,
            "left": grand_left,
            "pct_done": round(grand_done / grand_total * 100, 2) if grand_total > 0 else 0,
        },
    }


@app.get("/api/facets")
def get_facets() -> dict[str, Any]:
    """Return distinct values for filter dropdowns."""
    with connect(DB_PATH) as con:
        uni_cats = [
            r[0]
            for r in con.execute(
                "SELECT DISTINCT product_category FROM uni_foods WHERE product_category IS NOT NULL AND product_category != '' ORDER BY product_category"
            ).fetchall()
        ]
        uni_countries = [
            r[0]
            for r in con.execute(
                "SELECT DISTINCT country FROM uni_foods WHERE country IS NOT NULL AND country != '' ORDER BY country"
            ).fetchall()
        ]
        ready_cats = [
            r[0]
            for r in con.execute(
                "SELECT DISTINCT main_category FROM ready_foods WHERE main_category IS NOT NULL AND main_category != '' ORDER BY main_category"
            ).fetchall()
        ]
    return {
        "product_category": uni_cats,
        "country": uni_countries,
        "main_category": ready_cats,
    }


@app.get("/api/uni/{uni_id}")
def get_uni(uni_id: int) -> dict[str, Any]:
    with connect(DB_PATH) as con:
        row = con.execute("SELECT * FROM uni_foods WHERE id = ?", (int(uni_id),)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="uni_foods row not found")
        return dict(row)


@app.get("/api/ai_matches")
def get_ai_matches(
    category: str = "",
    min_score: float = 0.0,
    status: str = "pending",
    q: str = "",
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    """List AI-suggested matches grouped by UNI food, with filters."""
    limit = max(1, min(int(limit), 1000))
    offset = max(0, int(offset))

    where_parts = ["status = ?"]
    params: list[Any] = [status]

    if min_score > 0:
        where_parts.append("score >= ?")
        params.append(min_score)
    if category:
        where_parts.append("uni_category = ?")
        params.append(category)
    if q:
        where_parts.append("(lower(uni_food_name) LIKE ? OR lower(usda_food_name) LIKE ?)")
        qv = f"%{q.lower()}%"
        params.extend([qv, qv])

    where_sql = " AND ".join(where_parts)

    with connect(DB_PATH) as con:
        count_row = con.execute(
            f"SELECT COUNT(DISTINCT uni_id) AS c FROM ai_matches WHERE {where_sql}",
            params,
        ).fetchone()
        total_groups = int(count_row["c"]) if count_row else 0

        uni_ids_rows = con.execute(
            f"""
            SELECT DISTINCT uni_id FROM ai_matches
            WHERE {where_sql}
            ORDER BY uni_id
            LIMIT ? OFFSET ?
            """,
            params + [limit, offset],
        ).fetchall()
        uni_ids = [r["uni_id"] for r in uni_ids_rows]

        if not uni_ids:
            return {"items": [], "count": total_groups, "limit": limit, "offset": offset}

        placeholders = ",".join("?" for _ in uni_ids)
        all_matches = con.execute(
            f"""
            SELECT id, uni_id, uni_food_name, uni_category, rank, score,
                   fdc_id, usda_food_name, usda_category, common_tokens, status
            FROM ai_matches
            WHERE uni_id IN ({placeholders}) AND {where_sql}
            ORDER BY uni_id, rank
            """,
            list(uni_ids) + params,
        ).fetchall()

    grouped: dict[int, dict] = {}
    for r in all_matches:
        uid = r["uni_id"]
        if uid not in grouped:
            grouped[uid] = {
                "uni_id": uid,
                "uni_food_name": r["uni_food_name"],
                "uni_category": r["uni_category"],
                "suggestions": [],
            }
        grouped[uid]["suggestions"].append({
            "match_id": r["id"],
            "rank": r["rank"],
            "score": r["score"],
            "fdc_id": r["fdc_id"],
            "usda_food_name": r["usda_food_name"],
            "usda_category": r["usda_category"],
            "common_tokens": r["common_tokens"],
        })

    items = [grouped[uid] for uid in uni_ids if uid in grouped]
    return {"items": items, "count": total_groups, "limit": limit, "offset": offset}


class AiRejectBody(BaseModel):
    match_ids: list[int] = Field(default_factory=list)


@app.post("/api/ai_matches/reject")
def reject_ai_matches(body: AiRejectBody) -> dict[str, Any]:
    """Mark specific AI match suggestions as rejected."""
    ids = [int(x) for x in (body.match_ids or []) if x]
    if not ids:
        raise HTTPException(status_code=400, detail="No match_ids provided")
    with connect(DB_PATH) as con:
        placeholders = ",".join("?" for _ in ids)
        con.execute(
            f"UPDATE ai_matches SET status = 'rejected' WHERE id IN ({placeholders})",
            ids,
        )
        con.commit()
    return {"rejected": len(ids)}


class AiAcceptBody(BaseModel):
    uni_id: int
    match_ids: list[int] = Field(default_factory=list)


@app.post("/api/ai_matches/accept")
def accept_ai_matches(body: AiAcceptBody) -> dict[str, Any]:
    """Accept AI suggestions: write their fdc_ids to uni_foods and mark accepted."""
    uni_id = int(body.uni_id)
    match_ids = [int(x) for x in (body.match_ids or []) if x]
    if not match_ids:
        raise HTTPException(status_code=400, detail="No match_ids provided")

    with connect(DB_PATH) as con:
        placeholders = ",".join("?" for _ in match_ids)
        rows = con.execute(
            f"SELECT id, fdc_id FROM ai_matches WHERE id IN ({placeholders}) AND status = 'pending'",
            match_ids,
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=400, detail="No pending matches found for given ids")

        fdc_ids_to_add = {str(r["fdc_id"]).strip() for r in rows if r["fdc_id"]}
        if not fdc_ids_to_add:
            raise HTTPException(status_code=400, detail="No fdc_ids in selected matches")

        uni_row = con.execute(
            "SELECT id, fdc_ids FROM uni_foods WHERE id = ?", (uni_id,)
        ).fetchone()
        if not uni_row:
            raise HTTPException(status_code=404, detail="uni_foods row not found")

        existing = parse_fdc_ids(uni_row["fdc_ids"] or "")
        merged = existing.union(fdc_ids_to_add)
        new_value = format_fdc_ids(merged)
        added = len(merged) - len(existing)

        con.execute("UPDATE uni_foods SET fdc_ids = ? WHERE id = ?", (new_value, uni_id))
        con.execute(
            f"UPDATE ai_matches SET status = 'accepted' WHERE id IN ({placeholders})",
            match_ids,
        )
        con.commit()

    try:
        write_fdc_ids_to_excel({uni_id: new_value})
    except Exception as e:
        return {"uni_id": uni_id, "fdc_ids": new_value, "added": added, "excel_error": str(e)}

    return {"uni_id": uni_id, "fdc_ids": new_value, "added": added}


@app.get("/api/ai_matches/stats")
def get_ai_match_stats() -> dict[str, Any]:
    with connect(DB_PATH) as con:
        rows = con.execute(
            """
            SELECT status, COUNT(*) AS cnt
            FROM ai_matches
            GROUP BY status
            """
        ).fetchall()
    stats = {r["status"]: r["cnt"] for r in rows}
    return {
        "pending": stats.get("pending", 0),
        "accepted": stats.get("accepted", 0),
        "rejected": stats.get("rejected", 0),
        "total": sum(stats.values()),
    }


# ─── Accuracy Review Endpoints ───────────────────────────────


@app.get("/api/accuracy_reviews")
def get_accuracy_reviews(
    category: str = "",
    max_confidence: int = 100,
    min_confidence: int = 0,
    status: str = "",
    q: str = "",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List accuracy-scored existing matches with filters."""
    limit = max(1, min(int(limit), 500))
    offset = max(0, int(offset))

    where_parts: list[str] = []
    params: list[Any] = []

    if max_confidence < 100:
        where_parts.append("confidence <= ?")
        params.append(max_confidence)
    if min_confidence > 0:
        where_parts.append("confidence >= ?")
        params.append(min_confidence)
    if status:
        where_parts.append("status = ?")
        params.append(status)
    if category:
        where_parts.append("uni_category = ?")
        params.append(category)
    if q:
        qv = f"%{q.lower()}%"
        where_parts.append(
            "(lower(uni_food_name) LIKE ? OR lower(usda_food_name) LIKE ? OR fdc_id LIKE ?)"
        )
        params.extend([qv, qv, qv])

    where_sql = " AND ".join(where_parts) if where_parts else "1=1"

    with connect(DB_PATH) as con:
        count_row = con.execute(
            f"SELECT COUNT(*) AS c FROM accuracy_reviews WHERE {where_sql}",
            params,
        ).fetchone()
        total = int(count_row["c"]) if count_row else 0

        rows = con.execute(
            f"""
            SELECT id, uni_id, fdc_id, uni_food_name, usda_food_name,
                   uni_category, usda_category, confidence, reason, status
            FROM accuracy_reviews
            WHERE {where_sql}
            ORDER BY confidence ASC, uni_food_name
            LIMIT ? OFFSET ?
            """,
            params + [limit, offset],
        ).fetchall()

    items = [dict(r) for r in rows]
    return {"items": items, "count": total, "limit": limit, "offset": offset}


@app.get("/api/accuracy_reviews/stats")
def get_accuracy_stats() -> dict[str, Any]:
    with connect(DB_PATH) as con:
        rows = con.execute("""
            SELECT
              CASE
                WHEN confidence >= 80 THEN 'high'
                WHEN confidence >= 60 THEN 'good'
                WHEN confidence >= 40 THEN 'questionable'
                ELSE 'low'
              END AS bucket,
              COUNT(*) AS cnt
            FROM accuracy_reviews
            GROUP BY bucket
        """).fetchall()
        status_rows = con.execute("""
            SELECT status, COUNT(*) AS cnt FROM accuracy_reviews GROUP BY status
        """).fetchall()
        total = con.execute("SELECT COUNT(*) FROM accuracy_reviews").fetchone()[0]

    buckets = {r["bucket"]: r["cnt"] for r in rows}
    statuses = {r["status"]: r["cnt"] for r in status_rows}
    return {
        "total": total,
        "high": buckets.get("high", 0),
        "good": buckets.get("good", 0),
        "questionable": buckets.get("questionable", 0),
        "low": buckets.get("low", 0),
        "pending": statuses.get("pending", 0),
        "confirmed": statuses.get("confirmed", 0),
        "flagged": statuses.get("flagged", 0),
    }


class AccuracyConfirmBody(BaseModel):
    review_ids: list[int] = Field(default_factory=list)


@app.post("/api/accuracy_reviews/confirm")
def confirm_accuracy(body: AccuracyConfirmBody) -> dict[str, Any]:
    """User says 'this match IS accurate' - override the AI assessment."""
    ids = [int(x) for x in (body.review_ids or []) if x]
    if not ids:
        raise HTTPException(status_code=400, detail="No review_ids provided")
    with connect(DB_PATH) as con:
        ph = ",".join("?" for _ in ids)
        con.execute(
            f"UPDATE accuracy_reviews SET status = 'confirmed' WHERE id IN ({ph})",
            ids,
        )
        con.commit()
    return {"confirmed": len(ids)}


class AccuracyFlagBody(BaseModel):
    review_ids: list[int] = Field(default_factory=list)


@app.post("/api/accuracy_reviews/flag")
def flag_inaccurate(body: AccuracyFlagBody) -> dict[str, Any]:
    """Flag matches as likely inaccurate (for later removal)."""
    ids = [int(x) for x in (body.review_ids or []) if x]
    if not ids:
        raise HTTPException(status_code=400, detail="No review_ids provided")
    with connect(DB_PATH) as con:
        ph = ",".join("?" for _ in ids)
        con.execute(
            f"UPDATE accuracy_reviews SET status = 'flagged' WHERE id IN ({ph})",
            ids,
        )
        con.commit()
    return {"flagged": len(ids)}


@app.post("/api/accuracy_reviews/remove_flagged")
def remove_flagged_matches() -> dict[str, Any]:
    """Remove all flagged fdc_ids from uni_foods and update Excel."""
    with connect(DB_PATH) as con:
        flagged = con.execute("""
            SELECT uni_id, fdc_id FROM accuracy_reviews WHERE status = 'flagged'
        """).fetchall()

        if not flagged:
            return {"removed": 0}

        from collections import defaultdict
        grouped: dict[int, set[str]] = defaultdict(set)
        for r in flagged:
            grouped[int(r["uni_id"])].add(str(r["fdc_id"]))

        removed_count = 0
        updated_excel: dict[int, str] = {}
        for uni_id, fdc_ids_to_remove in grouped.items():
            row = con.execute(
                "SELECT fdc_ids FROM uni_foods WHERE id = ?", (uni_id,)
            ).fetchone()
            if not row:
                continue
            existing = parse_fdc_ids(row["fdc_ids"] or "")
            remaining = existing - fdc_ids_to_remove
            new_value = format_fdc_ids(remaining)
            con.execute(
                "UPDATE uni_foods SET fdc_ids = ? WHERE id = ?", (new_value, uni_id)
            )
            removed_count += len(existing) - len(remaining)
            updated_excel[uni_id] = new_value

        ph = ",".join("?" for _ in [r["id"] for r in flagged])
        con.execute(
            f"DELETE FROM accuracy_reviews WHERE id IN ({ph})",
            [r["id"] for r in flagged],
        )
        con.commit()

    if updated_excel:
        try:
            write_fdc_ids_to_excel(updated_excel)
        except Exception as e:
            return {"removed": removed_count, "excel_error": str(e)}

    return {"removed": removed_count}


class RemoveFdcIdsBody(BaseModel):
    fdc_ids: list[str] = Field(default_factory=list)


@app.post("/api/uni/{uni_id}/remove_fdc_ids")
def remove_fdc_ids(uni_id: int, body: RemoveFdcIdsBody) -> dict[str, Any]:
    """Remove the given fdc_ids from the uni_foods row."""
    to_remove = {str(x).strip() for x in (body.fdc_ids or []) if str(x).strip()}
    if not to_remove:
        raise HTTPException(status_code=400, detail="No fdc_ids provided to remove")

    with connect(DB_PATH) as con:
        row = con.execute(
            "SELECT id, fdc_ids FROM uni_foods WHERE id = ?",
            (int(uni_id),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="uni_foods row not found")

        existing = parse_fdc_ids(row["fdc_ids"] or "")
        remaining = existing - to_remove
        new_value = format_fdc_ids(remaining)

        con.execute(
            "UPDATE uni_foods SET fdc_ids = ? WHERE id = ?",
            (new_value, int(uni_id)),
        )
        con.commit()

    uni_id_int = int(uni_id)
    try:
        write_fdc_ids_to_excel({uni_id_int: new_value})
    except Exception as e:
        return {
            "id": uni_id_int,
            "fdc_ids": new_value,
            "removed": len(existing) - len(remaining),
            "excel_error": str(e),
        }

    return {
        "id": uni_id_int,
        "fdc_ids": new_value,
        "removed": len(existing) - len(remaining),
    }

