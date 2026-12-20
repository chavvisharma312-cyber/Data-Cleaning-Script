#!/usr/bin/env python3
"""Clean a messy orders CSV and print a short cleaning report.

Usage:
    python3 clean_orders.py [input.csv] [output.csv]

Defaults: messy-orders-sample.csv -> orders_clean.csv
Expected columns: order_id, order_date, customer_name, city, product,
                  quantity, unit_price, status
"""
import re
import sys

import pandas as pd

INPUT_FILE = "messy-orders-sample.csv"
OUTPUT_FILE = "orders_clean.csv"
REPORT_FILE = "cleaning_report.txt"

# Alternate spellings -> one standard name (keys are lower-case)
CITY_MAP = {
    "bombay": "Mumbai",
    "bangalore": "Bengaluru",
    "gurgaon": "Gurugram",
    "new delhi": "Delhi",
}
# Typos / variants -> one standard word (keys are lower-case)
STATUS_MAP = {
    "deliverd": "Delivered",
    "shiped": "Shipped",
    "canceled": "Cancelled",
}
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%d-%m-%y", "%b %d, %Y"]  # day first


# ---------- one function per fix ----------

def load_orders(path):
    """Load everything as text so nothing is changed silently."""
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def remove_duplicates(df, stats):
    before = len(df)
    df = df.drop_duplicates(keep="first")
    stats["duplicates_removed"] = before - len(df)
    return df


def clean_customer_names(df, stats):
    cleaned = df["customer_name"].str.strip().str.replace(r"\s+", " ", regex=True).str.title()
    stats["names_fixed"] = int((cleaned != df["customer_name"]).sum())
    df["customer_name"] = cleaned
    return df


def clean_cities(df, stats):
    base = df["city"].str.strip().str.lower()
    cleaned = base.map(lambda c: CITY_MAP.get(c, c.title()))
    stats["cities_fixed"] = int((cleaned != df["city"]).sum())
    df["city"] = cleaned
    return df


def clean_status(df, stats):
    base = df["status"].str.strip().str.lower()
    cleaned = base.map(lambda s: STATUS_MAP.get(s, s.title()))
    stats["status_fixed"] = int((cleaned != df["status"]).sum())
    df["status"] = cleaned
    return df


def parse_one_date(text):
    text = text.strip()
    if not text:
        return pd.NaT
    for fmt in DATE_FORMATS:
        try:
            return pd.to_datetime(text, format=fmt)
        except ValueError:
            continue
    return pd.NaT


def clean_dates(df, stats):
    parsed = df["order_date"].map(parse_one_date)
    stats["dates_standardised"] = int(
        (~df["order_date"].str.fullmatch(r"\d{4}-\d{2}-\d{2}") & parsed.notna()).sum()
    )
    stats["dates_blank"] = int(parsed.isna().sum())
    df["order_date"] = parsed.dt.strftime("%Y-%m-%d")  # blanks stay empty
    return df


def parse_one_price(text):
    text = text.strip()
    if not text:
        return float("nan")
    digits = re.sub(r"[^\d.]", "", text)  # drops ₹, Rs., INR, commas, spaces
    return float(digits) if digits else float("nan")


def clean_prices(df, stats):
    prices = df["unit_price"].map(parse_one_price)
    stats["prices_converted"] = int(
        (df["unit_price"].str.strip().ne("") & ~df["unit_price"].str.fullmatch(r"\d+\.\d{2}")).sum()
    )
    df["unit_price"] = prices
    return df


def fill_missing_prices(df, stats):
    """Blank price -> the price that product has in other rows (most common)."""
    known = df.dropna(subset=["unit_price"]).groupby("product")["unit_price"]
    product_price = known.agg(lambda s: s.mode().iloc[0])
    missing = df["unit_price"].isna()
    df.loc[missing, "unit_price"] = df.loc[missing, "product"].map(product_price)
    stats["prices_filled"] = int(missing.sum() - df["unit_price"].isna().sum())
    stats["prices_still_blank"] = int(df["unit_price"].isna().sum())
    return df


def clean_quantity(df, stats):
    """'2 pcs' -> 2. Blanks stay blank because the real quantity is unknown."""
    stripped = df["quantity"].str.strip()
    numbers = pd.to_numeric(stripped.str.extract(r"(\d+)")[0], errors="coerce")
    stats["quantity_text_fixed"] = int((stripped.str.contains(r"\D") & numbers.notna()).sum())
    stats["quantity_blank"] = int(numbers.isna().sum())
    df["quantity"] = numbers.astype("Int64")
    return df


def add_order_total(df):
    df["order_total"] = (df["quantity"] * df["unit_price"]).round(2)
    return df


# ---------- pipeline and report ----------

def clean_orders(df):
    stats = {"rows_before": len(df)}
    df = remove_duplicates(df, stats)
    df = clean_customer_names(df, stats)
    df = clean_cities(df, stats)
    df = clean_status(df, stats)
    df = clean_dates(df, stats)
    df = clean_prices(df, stats)
    df = fill_missing_prices(df, stats)
    df = clean_quantity(df, stats)
    df = add_order_total(df)
    stats["rows_after"] = len(df)
    return df.reset_index(drop=True), stats


def build_report(clean, stats):
    delivered = clean[(clean["status"] == "Delivered") & clean["order_total"].notna()]
    skipped = int(((clean["status"] == "Delivered") & clean["order_total"].isna()).sum())
    revenue = delivered.groupby("city")["order_total"].sum().sort_values(ascending=False)

    lines = [
        "CLEANING REPORT",
        "=" * 40,
        f"Rows before: {stats['rows_before']}",
        f"Rows after:  {stats['rows_after']}",
        "",
        "What changed:",
        f"  Exact duplicate rows removed:     {stats['duplicates_removed']}",
        f"  Customer names tidied:            {stats['names_fixed']}",
        f"  City spellings fixed:             {stats['cities_fixed']}",
        f"  Status words fixed:               {stats['status_fixed']}",
        f"  Dates converted to YYYY-MM-DD:    {stats['dates_standardised']}",
        f"  Dates left blank (missing):       {stats['dates_blank']}",
        f"  Prices converted to numbers:      {stats['prices_converted']}",
        f"  Blank prices filled from product: {stats['prices_filled']}",
        f"  Prices still blank:               {stats['prices_still_blank']}",
        f"  Quantities like '2 pcs' fixed:    {stats['quantity_text_fixed']}",
        f"  Quantities left blank (unknown):  {stats['quantity_blank']}",
        "",
        "Revenue by city (delivered orders only):",
    ]
    for city, amount in revenue.items():
        lines.append(f"  {city:<12} {amount:>12,.2f}")
    lines.append(f"  {'TOTAL':<12} {revenue.sum():>12,.2f}")
    lines.append(f"\nNote: {skipped} delivered orders have no quantity, so they are excluded from revenue.")
    return "\n".join(lines)


def main():
    input_file = sys.argv[1] if len(sys.argv) > 1 else INPUT_FILE
    output_file = sys.argv[2] if len(sys.argv) > 2 else OUTPUT_FILE

    clean, stats = clean_orders(load_orders(input_file))
    clean.to_csv(output_file, index=False)

    report = build_report(clean, stats)
    print(report)
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        f.write(report + "\n")
    print(f"\nSaved {output_file} and {REPORT_FILE}")


if __name__ == "__main__":
    main()
