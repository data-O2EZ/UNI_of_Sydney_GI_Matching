# Food Search Engine (UNI Sydney ↔ SR Legacy)

This is a local web app that lets you:

- Search **UNI Sydney** Glycemic Index foods and **SR Legacy (READY_processed)** foods using **all-keywords** matching (order/punctuation-insensitive)
- Pick one or more **Uni Sydney** row(s), then search and tick matching **SR Legacy** foods
- **Save** to append the selected `fdc_id`s into those Uni Sydney rows

**Saves write to the actual Excel file:** `data/UNI_Sydney_cleaned_glycemic_index.xlsx` gets a new column **`fdc_id`** (comma-separated IDs). The SQLite cache (`data/app.db`) is also updated.

## Data inputs

- `data/READY_processed_sr_food.xlsx` (sheet: `READY_processed_sr_food`, columns: `ing_name`, `fdc_id`)
- `data/UNI_Sydney_cleaned_glycemic_index.xlsx` (sheet: `final_glycemic_index`, column: `Food Name`)

## Matching logic (the “super sensitive lookup”)

Your query is split into keywords (letters/digits only). A row matches **only if every keyword is present** somewhere in the name.

Ranking boost:

- **Exact normalized match** (punctuation-insensitive) first
- Then names that contain the full query as a normalized phrase
- Then other all-keyword matches

Examples:

- `white bread` → rows containing both “white” AND “bread” anywhere, any order, punctuation ignored
- `white bread puffy` → rows containing all three words anywhere in the name

## Run it

From the project folder:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt --trusted-host pypi.org --trusted-host files.pythonhosted.org --trusted-host pypi.python.org
```

Start the server:

```bash
.venv/bin/uvicorn backend.main:app --reload --port 8000
```

Open the app:

- `http://127.0.0.1:8000/`

### Rebuilding the database

The first run imports both Excel files into `data/app.db` and builds search indexes.  
If you update the Excel files and want to rebuild the DB from scratch:

```bash
REBUILD_DB=1 .venv/bin/uvicorn backend.main:app --reload --port 8000
```

## Filters

- **Uni Sydney:** filter by Product Category and Country (dropdowns).
- **SR Legacy:** filter by Category (main_category from the READY sheet).

## Export

Use **Export Data** in the footer to download the current `UNI_Sydney_cleaned_glycemic_index.xlsx` file (including the `fdc_id` column after saves).

## What gets stored

- **Excel:** `data/UNI_Sydney_cleaned_glycemic_index.xlsx` — a new column **`fdc_id`** is added/updated with comma-separated FDC IDs for each row you save.
- **SQLite:** `data/app.db` — table `uni_foods.fdc_ids` is kept in sync for fast search and counts.

