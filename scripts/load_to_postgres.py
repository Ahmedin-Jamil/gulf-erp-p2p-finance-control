"""Load raw dirty ERP CSV files into PostgreSQL `bronze` schema (`gulf_erp_dw`).

Prompts securely for PostgreSQL credentials (or reads PGHOST/PGPORT/PGUSER/PGPASSWORD)
and verifies row counts after COPY ingestion.
"""

from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path

import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"
SCHEMA_SQL = BASE_DIR / "sql" / "01_bronze_schema.sql"

TABLE_LOAD_ORDER = [
    ("bronze.raw_vendors", "raw_vendors.csv"),
    ("bronze.raw_cost_centers", "raw_cost_centers.csv"),
    ("bronze.raw_materials", "raw_materials.csv"),
    ("bronze.raw_budgets", "raw_budgets.csv"),
    ("bronze.raw_purchase_orders", "raw_purchase_orders.csv"),
    ("bronze.raw_goods_receipts", "raw_goods_receipts.csv"),
    ("bronze.raw_vendor_invoices", "raw_vendor_invoices.csv"),
    ("bronze.raw_payments", "raw_payments.csv"),
]


def ensure_database(host: str, port: int, user: str, password: str, dbname: str) -> None:
    """Create the target database if it does not already exist."""
    conn = psycopg2.connect(host=host, port=port, user=user, password=password, dbname="postgres")
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (dbname,))
            if cur.fetchone() is None:
                cur.execute(f'CREATE DATABASE "{dbname}";')
                print(f"Created database '{dbname}' on port {port}.")
            else:
                print(f"Using existing database '{dbname}' on port {port}.")
    finally:
        conn.close()


def load_bronze(host: str, port: int, user: str, password: str, dbname: str) -> None:
    """Create bronze tables and COPY all 8 raw ERP CSVs cleanly."""
    conn = psycopg2.connect(host=host, port=port, user=user, password=password, dbname=dbname)
    try:
        with conn.cursor() as cur:
            cur.execute(SCHEMA_SQL.read_text(encoding="utf-8"))
            for table_name, csv_name in TABLE_LOAD_ORDER:
                csv_path = RAW_DIR / csv_name
                with csv_path.open("r", encoding="utf-8") as f:
                    cur.copy_expert(
                        f"COPY {table_name} FROM STDIN WITH (FORMAT csv, HEADER true);",
                        f,
                    )
                cur.execute(f"SELECT COUNT(*) FROM {table_name};")
                count = cur.fetchone()[0]
                print(f"Loaded {table_name:30s} -> {count:5d} rows")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Load raw ERP CSVs into PostgreSQL bronze schema.")
    parser.add_argument("--host", default=os.getenv("PGHOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PGPORT", "5432")))
    parser.add_argument("--user", default=os.getenv("PGUSER", "postgres"))
    parser.add_argument("--dbname", default="gulf_erp_dw")
    args = parser.parse_args()

    password = os.getenv("PGPASSWORD") or getpass.getpass(
        f"Enter PostgreSQL password for {args.user}@{args.host}:{args.port}: "
    )

    ensure_database(args.host, args.port, args.user, password, args.dbname)
    load_bronze(args.host, args.port, args.user, password, args.dbname)
    print("\nPhase 1 Bronze ingestion complete.")


if __name__ == "__main__":
    main()
