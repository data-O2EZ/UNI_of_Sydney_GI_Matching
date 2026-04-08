"""Write fdc_id column back to UNI Sydney Excel file."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .db import UNI_XLSX, connect

SHEET_NAME = "final_glycemic_index"
FDC_ID_COLUMN_TITLE = "fdc_id"


def write_fdc_ids_to_excel(
    uni_id_to_fdc_ids: dict[int, str],
    excel_path: Path = UNI_XLSX,
) -> None:
    """Write fdc_ids into the UNI Sydney Excel file in column 'fdc_id'.
    uni_id_to_fdc_ids: map uni_foods.id -> comma-separated fdc_ids string.
    """
    if not uni_id_to_fdc_ids:
        return

    import openpyxl

    path = Path(excel_path)
    if not path.exists():
        raise FileNotFoundError(f"Uni Sydney file not found: {path}")

    wb = openpyxl.load_workbook(path)
    if SHEET_NAME not in wb.sheetnames:
        raise ValueError(f"Sheet '{SHEET_NAME}' not found")
    ws = wb[SHEET_NAME]

    # Find column index for "Food Name" and "fdc_id"
    header_row = 1
    headers = [cell.value for cell in ws[header_row]]
    food_name_col = _find_column(headers, "Food Name")
    if food_name_col is None:
        raise ValueError("Column 'Food Name' not found")

    fdc_id_col = _find_column(headers, FDC_ID_COLUMN_TITLE)
    if fdc_id_col is None:
        fdc_id_col = len(headers) + 1
        ws.cell(row=header_row, column=fdc_id_col, value=FDC_ID_COLUMN_TITLE)

    # Load mapping: uni_id -> (excel_row or None, food_name)
    from .db import DB_PATH

    id_to_row: dict[int, tuple[int | None, str]] = {}
    with connect(DB_PATH) as con:
        for uid in uni_id_to_fdc_ids:
            r = con.execute(
                "SELECT excel_row, food_name FROM uni_foods WHERE id = ?",
                (uid,),
            ).fetchone()
            if r:
                id_to_row[uid] = (r["excel_row"], (r["food_name"] or "").strip())

    # Determine Excel row for each uni_id (use excel_row if set, else find by name)
    max_row = ws.max_row
    for uid, (excel_row, food_name) in id_to_row.items():
        row_num: int
        try:
            er = int(excel_row) if excel_row is not None and str(excel_row).strip() else None
        except (TypeError, ValueError):
            er = None
        if er is not None and 2 <= er <= max_row:
            row_num = er
        else:
            row_num = _find_row_by_food_name(ws, food_name_col, food_name, start_row=2)
            if row_num is None:
                continue
        # Value is already the full merged fdc_ids string from the DB
        ws.cell(row=row_num, column=fdc_id_col, value=uni_id_to_fdc_ids[uid])

    wb.save(path)


def _find_column(headers: list[Any], title: str) -> int | None:
    for i, h in enumerate(headers, start=1):
        if h is not None and str(h).strip().lower() == title.lower():
            return i
    return None


def _find_row_by_food_name(
    ws, food_name_col: int, food_name: str, start_row: int
) -> int | None:
    for row in range(start_row, ws.max_row + 1):
        val = ws.cell(row=row, column=food_name_col).value
        if val is not None and str(val).strip() == food_name:
            return row
    return None
