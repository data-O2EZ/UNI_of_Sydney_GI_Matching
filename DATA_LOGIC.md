# Data Storage & Update Logic

## 1. How data is stored and updated

### SQLite (in-memory cache for search)
- **`uni_foods`** table: One row per Uni Sydney food. Column **`fdc_ids`** stores comma-separated FDC IDs.
- **`ready_foods`** table: One row per SR Legacy food (read-only from Excel).
- When you **Save**, the selected `fdc_ids` are **merged** into each selected Uni row’s existing `fdc_ids` (no overwrite; existing IDs stay).

### Excel write-back
- File: `data/UNI_Sydney_cleaned_glycemic_index.xlsx`
- Sheet: `final_glycemic_index`
- A column **`fdc_id`** is added (or updated) with the comma-separated FDC IDs for each row.
- Each Uni Sydney row is identified by its Excel row number (`excel_row`) or by matching the `Food Name` cell.

### Batch save (30 Uni + 10 SR Legacy)
1. You select 30 Uni Sydney rows and 10 SR Legacy rows (so 10 fdc_ids).
2. On **Save**, the same 10 fdc_ids are added to **all 30** Uni rows.
3. Each Uni row receives: `its_existing_fdc_ids ∪ the_10_new_fdc_ids`.
4. All 30 Uni rows are updated in both SQLite and Excel.
5. There is no scrambling: each Uni row is updated independently with the same fdc_ids; row identities stay correct via `excel_row` or Food Name matching.
