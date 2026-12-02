"""Multi-page Flask Data Analytics Workbench for EDA Suite (Port 5003)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pandas as pd
from flask import Flask, jsonify, render_template, request, send_file

from eda_engine import (
    CLEANED_DIR,
    REPORTS_CACHE,
    UPLOADS_DIR,
    generate_custom_chart,
    read_csv_flexible,
    run_eda,
    safe_slug,
)
from generate_datasets import DATA_DIR, ensure_datasets

BASE_DIR = Path(__file__).resolve().parent

BUILTIN_DATASETS: dict[str, dict[str, str]] = {
    "retail_sales": {
        "name": "Retail Sales & Orders (Raw)",
        "file": "retail_sales_raw.csv",
        "description": "428 order records with missing ratings/discounts, duplicate rows, inconsistent region casing, and revenue outliers.",
    },
    "ecommerce_customers": {
        "name": "E-Commerce Customer Behavior (Raw)",
        "file": "ecommerce_customers_raw.csv",
        "description": "385 customer profiles with tenure, spend, support tickets, churn probability, missing fields, and spend spikes.",
    },
}


def get_all_datasets() -> dict[str, dict[str, str]]:
    catalog = dict(BUILTIN_DATASETS)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    for csv_path in sorted(UPLOADS_DIR.glob("*.csv")):
        slug = safe_slug(csv_path.stem)
        catalog[slug] = {
            "name": f"Uploaded: {csv_path.name}",
            "path": str(csv_path),
            "description": f"User-uploaded CSV dataset ({csv_path.name}).",
        }
    return catalog


def load_or_run_report(dataset_key: str) -> dict[str, Any]:
    catalog = get_all_datasets()
    meta = catalog.get(dataset_key)
    if not meta:
        raise KeyError("Dataset not found")
    cache_file = REPORTS_CACHE / f"{safe_slug(dataset_key)}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))

    src_path = Path(meta["path"]) if "path" in meta else (DATA_DIR / meta["file"])
    raw_df = read_csv_flexible(src_path.read_bytes())
    return run_eda(raw_df, dataset_key, title=meta["name"], description=meta["description"])


def create_app() -> Flask:
    app = Flask(
        __name__,
        template_folder=str(BASE_DIR / "templates"),
        static_folder=str(BASE_DIR / "static"),
    )
    ensure_datasets()
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)

    def resolve_active_key() -> str:
        req_key = request.args.get("dataset", "").strip()
        catalog = get_all_datasets()
        if req_key and req_key in catalog:
            return req_key
        return "retail_sales"

    # ---------- Multi-page Views ----------
    @app.get("/")
    def overview_page():
        key = resolve_active_key()
        return render_template(
            "overview.html",
            active_page="overview",
            page_title="Dataset Overview & Schema",
            datasets=get_all_datasets(),
            active_key=key,
        )

    @app.get("/quality")
    def quality_page():
        key = resolve_active_key()
        return render_template(
            "quality.html",
            active_page="quality",
            page_title="Data Cleaning & Outlier Audit",
            datasets=get_all_datasets(),
            active_key=key,
        )

    @app.get("/visualizations")
    def visualizations_page():
        key = resolve_active_key()
        return render_template(
            "visualizations.html",
            active_page="visualizations",
            page_title="Visual Analytics Studio",
            datasets=get_all_datasets(),
            active_key=key,
        )

    @app.get("/explorer")
    def explorer_page():
        key = resolve_active_key()
        return render_template(
            "explorer.html",
            active_page="explorer",
            page_title="Summary Stats & Data Explorer",
            datasets=get_all_datasets(),
            active_key=key,
        )

    # ---------- REST API ----------
    @app.get("/api/datasets")
    def list_datasets():
        return jsonify(get_all_datasets())

    @app.get("/api/analyze/<dataset_key>")
    def analyze_dataset(dataset_key: str):
        try:
            report = load_or_run_report(dataset_key)
        except KeyError:
            return jsonify({"error": "Dataset not found."}), 404
        return jsonify(report)

    @app.post("/api/upload")
    def upload_csv():
        if "file" not in request.files:
            return jsonify({"error": "Upload a CSV file in form field 'file'."}), 400
        file = request.files["file"]
        if not file.filename:
            return jsonify({"error": "No file selected."}), 400

        raw_bytes = file.read()
        try:
            raw_df = read_csv_flexible(raw_bytes)
        except Exception as exc:
            return jsonify({"error": f"Unable to parse CSV: {exc}"}), 400
        if raw_df.empty or len(raw_df.columns) == 0:
            return jsonify({"error": "Uploaded CSV is empty."}), 400

        slug = safe_slug(Path(file.filename).stem)
        dest_path = UPLOADS_DIR / f"{slug}.csv"
        dest_path.write_bytes(raw_bytes)

        report = run_eda(
            raw_df,
            slug,
            title=f"Uploaded: {file.filename}",
            description=f"Custom uploaded CSV dataset ({len(raw_df)} rows x {len(raw_df.columns)} columns).",
        )
        return jsonify(report)

    @app.post("/api/custom-chart")
    def custom_chart():
        payload = request.get_json(silent=True) or {}
        slug = str(payload.get("dataset", "")).strip()
        chart_type = str(payload.get("chart_type", "histogram")).strip()
        x_col = str(payload.get("x_col", "")).strip()
        y_col = str(payload.get("y_col", "")).strip() or None
        try:
            url = generate_custom_chart(slug, chart_type, x_col, y_col)
            return jsonify({"url": url})
        except Exception as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/download-cleaned/<slug>")
    def download_cleaned(slug: str):
        safe = safe_slug(slug)
        path = CLEANED_DIR / f"{safe}_cleaned.csv"
        if not path.exists():
            try:
                load_or_run_report(safe)
            except KeyError:
                return jsonify({"error": "Cleaned dataset not found."}), 404
        return send_file(path, as_attachment=True, download_name=f"{safe}_cleaned.csv")

    return app


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5003"))
    application = create_app()
    application.run(host="127.0.0.1", port=port, debug=False)
