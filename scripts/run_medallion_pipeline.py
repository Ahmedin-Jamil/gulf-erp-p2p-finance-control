"""One-shot Bronze -> Silver -> Gold PostgreSQL runner + Audit Report export."""

from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path

import psycopg2

from load_to_postgres import ensure_database, load_bronze

BASE_DIR = Path(__file__).resolve().parent.parent
SQL_DIR = BASE_DIR / "sql"
LOG_FILE = BASE_DIR / "logs" / "medallion_audit_report.txt"


def split_sql_statements(sql_text: str) -> list[str]:
    """Split standalone verification SELECT queries cleanly by semicolon."""
    return [stmt.strip() for stmt in sql_text.split(";") if stmt.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Silver + Gold layers and verify P2P metrics.")
    parser.add_argument("--host", default=os.getenv("PGHOST", "localhost"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PGPORT", "5432")))
    parser.add_argument("--user", default=os.getenv("PGUSER", "postgres"))
    parser.add_argument("--dbname", default="gulf_erp_dw")
    parser.add_argument("--reload-bronze", action="store_true", help="Reload Bronze tables from data/raw/*.csv first.")
    args = parser.parse_args()

    password = os.getenv("PGPASSWORD") or getpass.getpass(
        f"Enter PostgreSQL password for {args.user}@{args.host}:{args.port}: "
    )

    if args.reload_bronze:
        ensure_database(args.host, args.port, args.user, password, args.dbname)
        load_bronze(args.host, args.port, args.user, password, args.dbname)

    conn = psycopg2.connect(host=args.host, port=args.port, user=args.user, password=password, dbname=args.dbname)
    lines: list[str] = []

    def log(msg: str = "") -> None:
        print(msg)
        lines.append(msg)

    try:
        with conn.cursor() as cur:
            log("Running Phase 2: 02_silver_cleaning.sql ...")
            cur.execute((SQL_DIR / "02_silver_cleaning.sql").read_text(encoding="utf-8"))

            log("Running Phase 3: 03_gold_p2p_marts.sql ...")
            cur.execute((SQL_DIR / "03_gold_p2p_marts.sql").read_text(encoding="utf-8"))
        conn.commit()
        log("Silver & Gold build committed.\n")

        audit_sql = (SQL_DIR / "04_audit_and_reconciliation.sql").read_text(encoding="utf-8")
        queries = split_sql_statements(audit_sql)
        titles = [
            "DATA QUALITY & RECONCILIATION CHECKS",
            "3-WAY MATCH AUDIT BREAKDOWN",
            "AP AGING SUMMARY (AS-OF 2026-12-09)",
            "TOP 5 HIGH-RISK VENDORS",
            "COST CENTER BUDGET VS. ACTUALS",
        ]
        with conn.cursor() as cur:
            for title, stmt in zip(titles, queries):
                log(f"=== {title} ===")
                cur.execute(stmt)
                cols = [desc[0] for desc in cur.description]
                log(" | ".join(cols))
                log("-" * 78)
                for row in cur.fetchall():
                    log(" | ".join(str(x) for x in row))
                log()

        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        LOG_FILE.write_text("\n".join(lines), encoding="utf-8")
        print(f"Saved full audit report to: {LOG_FILE}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    main()
