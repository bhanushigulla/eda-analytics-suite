"""Generate realistic raw datasets with missing values, duplicates, and outliers for EDA."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"


def generate_retail_sales(n_rows: int = 420, seed: int = 101) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    regions = rng.choice(["South", "North", "West", "East", " south "], size=n_rows, p=[0.28, 0.25, 0.22, 0.20, 0.05])
    categories = rng.choice(["Electronics", "Home Office", "Furniture", "Accessories"], size=n_rows, p=[0.35, 0.25, 0.20, 0.20])
    channels = rng.choice(["Online", "Retail Store", "Partner"], size=n_rows, p=[0.52, 0.33, 0.15])

    units = rng.integers(1, 22, size=n_rows)
    base_price = np.where(
        categories == "Electronics", rng.uniform(120, 950, n_rows),
        np.where(categories == "Furniture", rng.uniform(150, 750, n_rows), rng.uniform(20, 220, n_rows))
    )
    unit_price = np.round(base_price, 2)
    discount_pct = np.round(rng.choice([0, 5, 10, 15, 20, 25], size=n_rows, p=[0.30, 0.20, 0.22, 0.14, 0.09, 0.05]).astype(float), 1)
    revenue = np.round(units * unit_price * (1.0 - discount_pct / 100.0), 2)
    rating = np.round(np.clip(rng.normal(4.15, 0.55, size=n_rows), 1.0, 5.0), 1)
    dates = pd.date_range("2025-01-01", periods=n_rows, freq="18h").strftime("%Y-%m-%d")

    df = pd.DataFrame({
        "Order_ID": [f"ORD-{2000 + i}" for i in range(n_rows)],
        "Order_Date": dates,
        "Region": regions,
        "Category": categories,
        "Channel": channels,
        "Units_Sold": units.astype(float),
        "Unit_Price": unit_price,
        "Discount_Pct": discount_pct,
        "Revenue": revenue,
        "Customer_Rating": rating,
    })

    # Inject outliers and missing values for EDA cleaning demonstration
    outlier_idx = rng.choice(n_rows, size=6, replace=False)
    df.loc[outlier_idx[:3], "Revenue"] *= 6.5
    df.loc[outlier_idx[3:], "Unit_Price"] *= 5.2

    for col, rate in [("Customer_Rating", 0.08), ("Discount_Pct", 0.06), ("Units_Sold", 0.03), ("Region", 0.03)]:
        mask = rng.random(n_rows) < rate
        df.loc[mask, col] = np.nan

    # Add 8 duplicate rows
    dupes = df.sample(8, random_state=seed)
    return pd.concat([df, dupes], ignore_index=True)


def generate_customer_behavior(n_rows: int = 380, seed: int = 202) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    segments = rng.choice(["Enterprise", "SMB", "Startup", "Consumer"], size=n_rows, p=[0.20, 0.35, 0.25, 0.20])
    age = rng.integers(21, 64, size=n_rows).astype(float)
    tenure = rng.integers(1, 72, size=n_rows).astype(float)
    annual_income = np.round(rng.lognormal(mean=10.8, sigma=0.45, size=n_rows), 0)
    monthly_spend = np.round(np.clip(annual_income / 380.0 + tenure * 2.4 + rng.normal(0, 45, n_rows), 25, 1400), 2)
    tickets = rng.poisson(lam=1.8, size=n_rows).astype(float)
    churn_score = np.round(np.clip(0.65 - tenure * 0.006 + tickets * 0.08 + rng.normal(0, 0.1, n_rows), 0.02, 0.98), 3)

    df = pd.DataFrame({
        "Customer_ID": [f"CUST-{5000 + i}" for i in range(n_rows)],
        "Segment": segments,
        "Age": age,
        "Tenure_Months": tenure,
        "Annual_Income_USD": annual_income,
        "Monthly_Spend": monthly_spend,
        "Support_Tickets": tickets,
        "Churn_Probability": churn_score,
    })

    # Inject anomalies & missing values
    df.loc[rng.choice(n_rows, size=4, replace=False), "Monthly_Spend"] *= 4.8
    for col, rate in [("Annual_Income_USD", 0.06), ("Age", 0.04), ("Support_Tickets", 0.05)]:
        df.loc[rng.random(n_rows) < rate, col] = np.nan
    dupes = df.sample(5, random_state=seed)
    return pd.concat([df, dupes], ignore_index=True)


def ensure_datasets() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    retail_path = DATA_DIR / "retail_sales_raw.csv"
    cust_path = DATA_DIR / "ecommerce_customers_raw.csv"
    if not retail_path.exists():
        generate_retail_sales().to_csv(retail_path, index=False)
    if not cust_path.exists():
        generate_customer_behavior().to_csv(cust_path, index=False)


if __name__ == "__main__":
    ensure_datasets()
    print("Generated EDA datasets in", DATA_DIR)
