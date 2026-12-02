"""Tests for multi-page EDA cleaning engine, cp1252 CSV upload, and chart endpoints."""

from __future__ import annotations

import importlib.util
import io
from pathlib import Path
import sys

PROJECT_DIR = Path(__file__).resolve().parents[1]
if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

_spec = importlib.util.spec_from_file_location("eda_app", PROJECT_DIR / "app.py")
_eda_app = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
_spec.loader.exec_module(_eda_app)
create_app = _eda_app.create_app
clean_dataframe = _eda_app.run_eda.__globals__["clean_dataframe"]
from generate_datasets import generate_retail_sales


def test_clean_dataframe_removes_dupes_and_missing() -> None:
    raw = generate_retail_sales()
    assert raw.duplicated().sum() > 0
    assert raw.isna().sum().sum() > 0
    cleaned, summary = clean_dataframe(raw)
    assert summary["duplicates_removed"] > 0
    assert summary["missing_cells_after"] == 0
    assert cleaned.isna().sum().sum() == 0


def test_eda_multipage_and_latin1_upload() -> None:
    app = create_app()
    app.config["TESTING"] = True
    client = app.test_client()

    for route in ["/", "/quality", "/visualizations", "/explorer"]:
        assert client.get(route).status_code == 200, f"Failed on {route}"

    res = client.get("/api/analyze/retail_sales")
    assert res.status_code == 200
    data = res.get_json()
    assert len(data["charts"]) >= 3

    # Test exact non-UTF8 byte 0xf6 ('ö' in cp1252/latin-1) that failed previously
    csv_bytes = "City;Sales;Units\nMölndal;1200;10\nGöteborg;1850;15\nMölndal;;12\nMalmö;2100;18".encode("cp1252")
    up_res = client.post(
        "/api/upload",
        data={"file": (io.BytesIO(csv_bytes), "nordic_sales.csv")},
        content_type="multipart/form-data",
    )
    assert up_res.status_code == 200
    up_data = up_res.get_json()
    assert up_data["cleaning_summary"]["cleaned_rows"] == 4
    assert up_data["cleaning_summary"]["missing_cells_after"] == 0

    chart_res = client.post(
        "/api/custom-chart",
        json={"dataset": up_data["slug"], "chart_type": "scatter", "x_col": "Units", "y_col": "Sales"},
    )
    assert chart_res.status_code == 200

    # Clean up temporary test upload artifacts
    for p in [
        PROJECT_DIR / "data" / "uploads" / "nordic_sales.csv",
        PROJECT_DIR / "data" / "cleaned" / "nordic_sales_cleaned.csv",
        PROJECT_DIR / "data" / "reports_cache" / "nordic_sales.json",
    ]:
        if p.exists():
            p.unlink()
