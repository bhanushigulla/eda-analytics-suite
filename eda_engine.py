"""Automated Exploratory Data Analysis (EDA) engine using Pandas, NumPy, Matplotlib & Seaborn."""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

BASE_DIR = Path(__file__).resolve().parent
CHARTS_ROOT = BASE_DIR / "static" / "charts"
CLEANED_DIR = BASE_DIR / "data" / "cleaned"
UPLOADS_DIR = BASE_DIR / "data" / "uploads"
REPORTS_CACHE = BASE_DIR / "data" / "reports_cache"


def safe_slug(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]+", "_", name).strip("_").lower() or "dataset"


def read_csv_flexible(raw_bytes: bytes) -> pd.DataFrame:
    """Parse CSV bytes safely across UTF-8, UTF-8-SIG, CP1252, Latin-1, and UTF-16 with delimiter sniffing."""
    if raw_bytes.startswith(b"PK\x03\x04"):
        raise ValueError("This appears to be a compressed/Excel (.xlsx/.zip) file. Please export or save it as .csv (CSV UTF-8 or CSV) and upload again.")

    last_err: Exception | None = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1", "utf-16"):
        try:
            text = raw_bytes.decode(enc)
            if "\x00" in text and enc != "utf-16":
                continue
            sample = text[:4096]
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                sep = dialect.delimiter
            except csv.Error:
                sep = ","
            df = pd.read_csv(io.StringIO(text), sep=sep, on_bad_lines="skip")
            if df.shape[1] == 1 and ";" in sample:
                df = pd.read_csv(io.StringIO(text), sep=";", on_bad_lines="skip")
            return df
        except Exception as exc:
            last_err = exc
            continue
    raise ValueError(f"Could not decode CSV file: {last_err}")


def clean_dataframe(raw_df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Apply deduplication, whitespace/case cleanup, missing-value imputation, and IQR outlier capping."""
    df = raw_df.copy()
    initial_rows = len(df)
    dup_count = int(df.duplicated().sum())
    df = df.drop_duplicates().reset_index(drop=True)

    text_cols = df.select_dtypes(include=["object", "string"]).columns.tolist()
    for col in text_cols:
        cleaned_series = df[col].astype("string").str.strip()
        non_null = cleaned_series.dropna()
        if 0 < non_null.nunique() <= 20 and not non_null.str.contains(r"@|^\d{4}-\d{2}-\d{2}$", regex=True).any():
            if not col.lower().endswith("_id"):
                cleaned_series = cleaned_series.str.title()
        df[col] = cleaned_series

    missing_before = {
        col: {"count": int(raw_df[col].isna().sum()), "pct": round(float(raw_df[col].isna().mean() * 100), 2)}
        for col in raw_df.columns
    }

    numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()
    outlier_report: list[dict[str, Any]] = []
    for col in numeric_cols:
        series = pd.to_numeric(df[col], errors="coerce")
        median_val = float(series.median()) if not series.dropna().empty else 0.0
        df[col] = series.fillna(median_val)

        q1 = float(df[col].quantile(0.25))
        q3 = float(df[col].quantile(0.75))
        iqr = q3 - q1
        lower = q1 - 1.5 * iqr
        upper = q3 + 1.5 * iqr
        outlier_mask = (df[col] < lower) | (df[col] > upper)
        outlier_cnt = int(outlier_mask.sum())
        outlier_report.append(
            {
                "column": col,
                "q1": round(q1, 2),
                "q3": round(q3, 2),
                "iqr": round(iqr, 2),
                "lower_bound": round(lower, 2),
                "upper_bound": round(upper, 2),
                "outliers_detected": outlier_cnt,
            }
        )
        if iqr > 0 and outlier_cnt > 0:
            df[col] = df[col].clip(lower=lower, upper=upper)

    for col in text_cols:
        if df[col].isna().any():
            mode_vals = df[col].dropna().mode()
            fill_val = str(mode_vals.iloc[0]) if not mode_vals.empty else "Unknown"
            df[col] = df[col].fillna(fill_val)

    cleaning_summary = {
        "initial_rows": initial_rows,
        "cleaned_rows": len(df),
        "duplicates_removed": dup_count,
        "missing_cells_before": int(raw_df.isna().sum().sum()),
        "missing_cells_after": int(df.isna().sum().sum()),
        "missing_by_column": missing_before,
        "outlier_report": outlier_report,
    }
    return df, cleaning_summary


def generate_charts(raw_df: pd.DataFrame, clean_df: pd.DataFrame, slug: str) -> list[dict[str, str]]:
    out_dir = CHARTS_ROOT / slug
    out_dir.mkdir(parents=True, exist_ok=True)
    plt.style.use("dark_background")
    plt.rcParams.update({
        "figure.facecolor": "#181a1f",
        "axes.facecolor": "#181a1f",
        "axes.edgecolor": "#2e323c",
        "axes.labelcolor": "#a1a1aa",
        "xtick.color": "#a1a1aa",
        "ytick.color": "#a1a1aa",
        "text.color": "#f4f4f5",
    })

    charts: list[dict[str, str]] = []
    numeric_cols = clean_df.select_dtypes(include=[np.number]).columns.tolist()
    cat_cols = [
        c for c in clean_df.select_dtypes(include=["object", "string", "category"]).columns
        if 1 < clean_df[c].nunique() <= 15 and not c.lower().endswith("_id")
    ]

    # 1. Missing Values Audit (Before Cleaning)
    missing_pct = (raw_df.isna().mean() * 100).sort_values(ascending=True).tail(15)
    fig, ax = plt.subplots(figsize=(6.4, max(3.6, 0.35 * len(missing_pct))))
    colors = ["#f87171" if v > 0 else "#4ade80" for v in missing_pct.values]
    ax.barh(missing_pct.index, missing_pct.values, color=colors)
    ax.set_title("Missing value audit (% before cleaning)")
    ax.set_xlabel("Missing %")
    ax.grid(axis="x", color="#272a33", linewidth=0.7)
    fig.tight_layout()
    fig.savefig(out_dir / "missing_audit.png", dpi=135)
    plt.close(fig)
    charts.append({"title": "Missing value audit", "url": f"/static/charts/{slug}/missing_audit.png"})

    # 2. Numeric Distributions
    plot_nums = numeric_cols[:4]
    if plot_nums:
        cols_n = 2 if len(plot_nums) > 1 else 1
        rows_n = int(np.ceil(len(plot_nums) / cols_n))
        fig, axes = plt.subplots(rows_n, cols_n, figsize=(7.6, 3.2 * rows_n))
        axes_flat = np.atleast_1d(axes).ravel()
        for idx, col in enumerate(plot_nums):
            sns.histplot(clean_df[col], kde=clean_df[col].nunique() > 3, color="#38bdf8", ax=axes_flat[idx], bins=22)
            axes_flat[idx].set_title(f"Distribution: {col}")
            axes_flat[idx].grid(axis="y", color="#272a33", linewidth=0.6)
        for idx in range(len(plot_nums), len(axes_flat)):
            axes_flat[idx].axis("off")
        fig.tight_layout()
        fig.savefig(out_dir / "distributions.png", dpi=135)
        plt.close(fig)
        charts.append({"title": "Feature distributions (cleaned)", "url": f"/static/charts/{slug}/distributions.png"})

    # 3. Correlation Heatmap (limit to top 10 numeric columns so wide CSVs remain readable)
    heat_cols = numeric_cols[:10]
    if len(heat_cols) >= 2:
        corr = clean_df[heat_cols].corr()
        fig, ax = plt.subplots(figsize=(6.6, 5.2))
        sns.heatmap(corr, annot=len(heat_cols) <= 8, fmt=".2f", cmap="vlag", center=0, ax=ax, square=False)
        ax.set_title("Pearson correlation matrix")
        fig.tight_layout()
        fig.savefig(out_dir / "correlation_heatmap.png", dpi=135)
        plt.close(fig)
        charts.append({"title": "Correlation heatmap", "url": f"/static/charts/{slug}/correlation_heatmap.png"})

    # 4. Categorical Comparison
    if cat_cols and numeric_cols:
        cat_col = cat_cols[0]
        num_col = numeric_cols[-1] if len(numeric_cols) > 1 else numeric_cols[0]
        fig, ax = plt.subplots(figsize=(6.6, 4.4))
        order = clean_df.groupby(cat_col)[num_col].mean().sort_values(ascending=False).head(10).index
        sub = clean_df[clean_df[cat_col].isin(order)]
        sns.boxplot(data=sub, x=cat_col, y=num_col, order=order, color="#38bdf8", ax=ax)
        ax.set_title(f"{num_col} by {cat_col}")
        ax.tick_params(axis="x", rotation=20)
        ax.grid(axis="y", color="#272a33", linewidth=0.6)
        fig.tight_layout()
        fig.savefig(out_dir / "category_comparison.png", dpi=135)
        plt.close(fig)
        charts.append({"title": f"{num_col} by {cat_col}", "url": f"/static/charts/{slug}/category_comparison.png"})

    return charts


def generate_custom_chart(slug: str, chart_type: str, x_col: str, y_col: str | None = None) -> str:
    cleaned_path = CLEANED_DIR / f"{safe_slug(slug)}_cleaned.csv"
    if not cleaned_path.exists():
        raise FileNotFoundError("Cleaned dataset not found. Run analysis first.")
    df = pd.read_csv(cleaned_path)
    if x_col not in df.columns:
        raise ValueError(f"Column '{x_col}' not found.")
    if y_col and y_col not in df.columns:
        raise ValueError(f"Column '{y_col}' not found.")

    out_dir = CHARTS_ROOT / safe_slug(slug)
    out_dir.mkdir(parents=True, exist_ok=True)
    plt.style.use("dark_background")
    plt.rcParams.update({
        "figure.facecolor": "#181a1f",
        "axes.facecolor": "#181a1f",
        "axes.edgecolor": "#2e323c",
        "axes.labelcolor": "#a1a1aa",
        "xtick.color": "#a1a1aa",
        "ytick.color": "#a1a1aa",
        "text.color": "#f4f4f5",
    })

    fig, ax = plt.subplots(figsize=(7.6, 4.6))
    if chart_type == "histogram":
        if pd.api.types.is_numeric_dtype(df[x_col]):
            sns.histplot(df[x_col], kde=True, color="#38bdf8", ax=ax, bins=25)
        else:
            top = df[x_col].astype(str).value_counts().head(12)
            sns.barplot(x=top.index, y=top.values, color="#38bdf8", ax=ax)
            ax.tick_params(axis="x", rotation=20)
        ax.set_title(f"Distribution: {x_col}")
    elif chart_type == "scatter" and y_col:
        sns.scatterplot(data=df, x=x_col, y=y_col, color="#38bdf8", alpha=0.8, ax=ax)
        ax.set_title(f"Scatter plot: {x_col} vs {y_col}")
    elif chart_type == "bar" and y_col:
        grouped = df.groupby(x_col)[y_col].mean().sort_values(ascending=False).head(12)
        sns.barplot(x=grouped.index.astype(str), y=grouped.values, color="#38bdf8", ax=ax)
        ax.set_title(f"Mean {y_col} by {x_col}")
        ax.tick_params(axis="x", rotation=20)
    elif chart_type == "boxplot" and y_col:
        top_cats = df[x_col].astype(str).value_counts().head(10).index
        sub = df[df[x_col].astype(str).isin(top_cats)]
        sns.boxplot(data=sub, x=x_col, y=y_col, color="#38bdf8", ax=ax)
        ax.set_title(f"Boxplot: {y_col} across {x_col}")
        ax.tick_params(axis="x", rotation=20)
    else:
        raise ValueError("Unsupported chart configuration. Select valid X and Y columns.")

    ax.grid(color="#272a33", linewidth=0.6)
    fig.tight_layout()
    out_path = out_dir / "custom_chart.png"
    fig.savefig(out_path, dpi=140)
    plt.close(fig)
    return f"/static/charts/{safe_slug(slug)}/custom_chart.png"


def run_eda(raw_df: pd.DataFrame, dataset_name: str, title: str = "", description: str = "") -> dict[str, Any]:
    slug = safe_slug(dataset_name)
    clean_df, cleaning_summary = clean_dataframe(raw_df)

    CLEANED_DIR.mkdir(parents=True, exist_ok=True)
    cleaned_path = CLEANED_DIR / f"{slug}_cleaned.csv"
    clean_df.to_csv(cleaned_path, index=False)

    charts = generate_charts(raw_df, clean_df, slug)

    numeric_cols = clean_df.select_dtypes(include=[np.number]).columns.tolist()
    stats_rows: list[dict[str, Any]] = []
    for col in numeric_cols:
        s = clean_df[col]
        skew_val = float(s.skew()) if len(s) > 2 else 0.0
        stats_rows.append(
            {
                "column": col,
                "mean": round(float(s.mean()), 2),
                "median": round(float(s.median()), 2),
                "std": round(float(s.std(ddof=1)) if len(s) > 1 else 0.0, 2),
                "min": round(float(s.min()), 2),
                "max": round(float(s.max()), 2),
                "skew": round(0.0 if np.isnan(skew_val) else skew_val, 2),
            }
        )

    insights: list[str] = [
        f"Removed {cleaning_summary['duplicates_removed']} duplicate rows and imputed {cleaning_summary['missing_cells_before']} missing cells.",
    ]
    total_outliers = sum(item["outliers_detected"] for item in cleaning_summary["outlier_report"])
    insights.append(f"Detected and IQR-capped {total_outliers} numeric outlier values across {len(numeric_cols)} numeric features.")

    if len(numeric_cols) >= 2:
        corr = clean_df[numeric_cols].corr().abs()
        corr_arr = np.nan_to_num(corr.to_numpy(copy=True), nan=0.0)
        np.fill_diagonal(corr_arr, 0.0)
        max_idx = np.unravel_index(np.argmax(corr_arr), corr_arr.shape)
        c1, c2 = corr.index[max_idx[0]], corr.columns[max_idx[1]]
        r_val = clean_df[c1].corr(clean_df[c2])
        if pd.notna(r_val):
            insights.append(f"Strongest linear relationship: {c1} vs {c2} (r = {r_val:.2f}).")

    preview_cols = list(clean_df.columns)
    preview_rows = clean_df.head(60).astype(str).to_dict(orient="records")

    report = {
        "dataset": dataset_name,
        "slug": slug,
        "title": title or dataset_name,
        "description": description or f"{len(raw_df)} rows x {len(raw_df.columns)} columns",
        "columns": [
            {
                "name": c,
                "dtype": str(raw_df[c].dtype),
                "is_numeric": bool(c in numeric_cols),
                "unique": int(clean_df[c].nunique()),
                "missing_before": cleaning_summary["missing_by_column"][c]["count"],
                "missing_pct": cleaning_summary["missing_by_column"][c]["pct"],
            }
            for c in raw_df.columns
        ],
        "cleaning_summary": cleaning_summary,
        "numeric_stats": stats_rows,
        "insights": insights,
        "charts": charts,
        "preview_columns": preview_cols,
        "preview_rows": preview_rows,
    }

    REPORTS_CACHE.mkdir(parents=True, exist_ok=True)
    (REPORTS_CACHE / f"{slug}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
