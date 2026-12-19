"""Extract live P2P records from Odoo 17 (`XML-RPC`) into an isolated PostgreSQL Medallion DW.

By default, loads into `gulf_erp_odoo_dw` on Docker PostgreSQL (`localhost:5434`) so the primary
`gulf_erp_dw` database (`localhost:5432`, backing the live Power BI dashboard) remains 100% untouched.

Executes the exact same enterprise SQL layers:
  1. sql/01_bronze_schema.sql
  2. Live XML-RPC extraction from Odoo 17 -> bronze.raw_*
  3. sql/02_silver_cleaning.sql
  4. sql/03_gold_p2p_marts.sql
  5. sql/04_audit_and_reconciliation.sql (7 / 7 Automated Integrity & Penny-Reconciliation Checks)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import xmlrpc.client
from pathlib import Path
from typing import Any

import psycopg2
from psycopg2.extensions import ISOLATION_LEVEL_AUTOCOMMIT
from psycopg2.extras import execute_values

BASE_DIR = Path(__file__).resolve().parent.parent
SQL_DIR = BASE_DIR / "sql"
REPORT_PATH = BASE_DIR / "logs" / "odoo_live_audit_report.txt"

ANNUAL_BUDGET_BASELINES = {
    "CC-100": 480000.00,
    "CC-200": 360000.00,
    "CC-300": 240000.00,
    "CC-400": 180000.00,
    "CC-500": 240000.00,
    "CC-600": 180000.00,
}


class OdooExtractor:
    def __init__(self, url: str, db: str, user: str, password: str) -> None:
        self.url = url
        self.db = db
        self.user = user
        self.password = password
        self.common = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/common", allow_none=True)
        self.models = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/object", allow_none=True)
        uid = self.common.authenticate(db, user, password, {})
        if not uid:
            raise RuntimeError(f"Could not authenticate with Odoo at {url} (db={db}, user={user})")
        self.uid = uid

    def search_read(self, model: str, domain: list[Any], fields: list[str]) -> list[dict[str, Any]]:
        return self.models.execute_kw(
            self.db, self.uid, self.password, model, "search_read", [domain], {"fields": fields}
        )


def parse_kv_notes(raw_text: str | bool | None) -> dict[str, str]:
    if not raw_text or not isinstance(raw_text, str):
        return {}
    clean = re.sub(r"<[^>]+>", "", raw_text).strip()
    out: dict[str, str] = {}
    for token in clean.split("|"):
        if "=" in token:
            k, v = token.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def ensure_dw_database(host: str, port: int, user: str, password: str, dbname: str) -> None:
    conn = psycopg2.connect(host=host, port=port, user=user, password=password, dbname="postgres")
    conn.set_isolation_level(ISOLATION_LEVEL_AUTOCOMMIT)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s;", (dbname,))
            if cur.fetchone() is None:
                cur.execute(f'CREATE DATABASE "{dbname}";')
                print(f"Created isolated analytical database '{dbname}' on {host}:{port}.")
            else:
                print(f"Using isolated analytical database '{dbname}' on {host}:{port}.")
    finally:
        conn.close()


def extract_from_odoo(odoo: OdooExtractor) -> dict[str, list[tuple[Any, ...]]]:
    print(f"Extracting live P2P records via XML-RPC from {odoo.url} ({odoo.db})...")

    # 1. Vendors
    partners = odoo.search_read(
        "res.partner",
        [["supplier_rank", ">", 0]],
        ["id", "ref", "name", "city", "country_id", "vat", "comment", "property_supplier_payment_term_id", "category_id"],
    )
    cats = {
        c["id"]: c["name"]
        for c in odoo.search_read("res.partner.category", [], ["id", "name"])
    }

    partner_id_to_code: dict[int, str] = {}
    raw_vendors: list[tuple[Any, ...]] = []
    for p in partners:
        v_code = (p["ref"] or f"VND-ODOO-{p['id']:03d}").strip()
        partner_id_to_code[p["id"]] = v_code
        raw_comment = re.sub(r"<[^>]+>", "", str(p.get("comment") or "")).strip()
        kv = parse_kv_notes(raw_comment)

        tier = kv.get("vendor_tier", "")
        if not tier:
            for cid in p.get("category_id", []):
                cname = cats.get(cid, "")
                if "Tier:" in cname:
                    tier = cname.split("Tier:", 1)[1].strip()
                    break
        if not tier:
            m_tier = re.search(r"Vendor Tier:\s*([A-Za-z]+)", raw_comment)
            tier = m_tier.group(1).strip() if m_tier else "Approved"

        days_str = kv.get("payment_terms_days", "")
        if days_str.isdigit():
            terms_days = int(days_str)
        elif p.get("property_supplier_payment_term_id"):
            m = re.search(r"(\d+)", p["property_supplier_payment_term_id"][1])
            terms_days = int(m.group(1)) if m else 30
        else:
            terms_days = 30

        if "early_discount_pct" in kv:
            disc_pct = float(kv["early_discount_pct"])
        else:
            m_disc = re.search(r"Early Payment Discount:\s*(\d+(?:\.\d+)?)%", raw_comment)
            disc_pct = round(float(m_disc.group(1)) / 100.0, 4) if m_disc else 0.0
        city = (p.get("city") or "Dammam")
        country = p["country_id"][1] if p.get("country_id") else "Saudi Arabia"
        tax_id = (p.get("vat") or "300000000000003").strip()

        raw_vendors.append((v_code, p["name"], city, country, terms_days, disc_pct, tier, tax_id))

    default_vendor_code = raw_vendors[0][0] if raw_vendors else "VND-001"

    # 2. Cost Centers (Analytic Accounts)
    analytics = odoo.search_read("account.analytic.account", [], ["id", "code", "name"])
    analytic_id_to_code: dict[str, str] = {}
    raw_cost_centers: list[tuple[Any, ...]] = []
    for a in analytics:
        cc_code = (a["code"] or f"CC-{a['id']:03d}").strip()
        analytic_id_to_code[str(a["id"])] = cc_code
        annual_sar = ANNUAL_BUDGET_BASELINES.get(cc_code, 240000.00)
        raw_cost_centers.append((cc_code, a["name"], annual_sar))

    default_cc_code = raw_cost_centers[0][0] if raw_cost_centers else "CC-100"

    # 3. Warehouses & Picking Types -> City lookup
    wh_records = odoo.search_read("stock.warehouse", [], ["id", "name", "code", "partner_id"])
    wh_partner_ids = [w["partner_id"][0] for w in wh_records if w.get("partner_id")]
    wh_partners = {
        p["id"]: (p.get("city") or "Dammam")
        for p in odoo.search_read("res.partner", [["id", "in", wh_partner_ids]], ["id", "city"])
    }
    wh_id_to_city = {
        w["id"]: wh_partners.get(w["partner_id"][0], "Dammam") if w.get("partner_id") else "Dammam"
        for w in wh_records
    }
    pick_types = odoo.search_read("stock.picking.type", [], ["id", "warehouse_id"])
    ptype_to_city = {
        pt["id"]: wh_id_to_city.get(pt["warehouse_id"][0], "Dammam") if pt.get("warehouse_id") else "Dammam"
        for pt in pick_types
    }

    # 4. Materials (Storable Products — read native UoM & product.supplierinfo)
    supplier_rows = odoo.search_read(
        "product.supplierinfo",
        [],
        ["id", "product_tmpl_id", "partner_id", "sequence"],
    )
    tmpl_to_pref_vendor: dict[int, str] = {}
    for row in sorted(supplier_rows, key=lambda r: (r.get("sequence", 10), r["id"])):
        tmpl_id = row["product_tmpl_id"][0]
        v_id = row["partner_id"][0]
        if tmpl_id not in tmpl_to_pref_vendor and v_id in partner_id_to_code:
            tmpl_to_pref_vendor[tmpl_id] = partner_id_to_code[v_id]

    products = odoo.search_read(
        "product.product",
        [["purchase_ok", "=", True]],
        ["id", "default_code", "name", "product_tmpl_id", "categ_id", "uom_id", "standard_price"],
    )
    uom_labels = {"UNITS": "EA", "UNIT": "EA", "EACH": "EA", "M": "M", "SET": "SET"}
    prod_id_to_code: dict[int, str] = {}
    raw_materials: list[tuple[Any, ...]] = []
    valid_vendor_codes = {v[0] for v in raw_vendors}
    for prod in products:
        m_code = (prod["default_code"] or f"MAT-ODOO-{prod['id']:03d}").strip()
        prod_id_to_code[prod["id"]] = m_code
        raw_uom = (prod["uom_id"][1].strip().upper() if prod.get("uom_id") else "EA")
        uom = uom_labels.get(raw_uom, raw_uom[:8])
        tmpl_id = prod["product_tmpl_id"][0] if prod.get("product_tmpl_id") else None
        pref_v = tmpl_to_pref_vendor.get(tmpl_id, default_vendor_code) if tmpl_id else default_vendor_code
        if pref_v not in valid_vendor_codes:
            pref_v = default_vendor_code
        grp = prod["categ_id"][1] if prod.get("categ_id") else "Industrial Supplies"
        std_cost = round(float(prod.get("standard_price") or 100.0), 2)
        raw_materials.append((m_code, prod["name"], grp, uom, std_cost, pref_v))

    # 5. Purchase Orders & Lines
    pos = odoo.search_read(
        "purchase.order",
        [["state", "!=", "cancel"]],
        ["id", "name", "partner_id", "date_order", "date_planned", "state", "user_id", "picking_type_id", "order_line"],
    )
    po_lines = odoo.search_read(
        "purchase.order.line",
        [["order_id", "in", [p["id"] for p in pos]]],
        ["id", "order_id", "product_id", "product_qty", "price_unit", "analytic_distribution"],
    )
    lines_by_po: dict[int, list[dict[str, Any]]] = {}
    for ln in po_lines:
        if ln.get("product_id"):
            lines_by_po.setdefault(ln["order_id"][0], []).append(ln)

    poline_to_dw_poid: dict[int, str] = {}
    po_name_to_first_dw_poid: dict[str, str] = {}
    raw_purchase_orders: list[tuple[Any, ...]] = []
    active_months: set[str] = {f"2026-{m:02d}" for m in range(1, 13)}

    for po in pos:
        p_lines = lines_by_po.get(po["id"], [])
        if not p_lines:
            continue
        v_id = po["partner_id"][0]
        if v_id not in partner_id_to_code:
            # Auto-register ad-hoc supplier created during a UI test
            v_code = f"VND-ODOO-{v_id:03d}"
            partner_id_to_code[v_id] = v_code
            raw_vendors.append((v_code, po["partner_id"][1], "Dammam", "Saudi Arabia", 30, 0.0, "Approved", "300000000000003"))
        v_code = partner_id_to_code[v_id]

        po_date = str(po["date_order"])[:10]
        planned_date = str(po.get("date_planned") or po["date_order"])[:10]
        active_months.add(po_date[:7])

        po_status = "Approved" if po["state"] in ("purchase", "done") else "Pending Approval"
        buyer_name = po["user_id"][1] if po.get("user_id") else "Procurement Buyer"
        wh_city = ptype_to_city.get(po["picking_type_id"][0], "Dammam") if po.get("picking_type_id") else "Dammam"

        for idx, ln in enumerate(p_lines, start=1):
            dw_po_id = po["name"] if len(p_lines) == 1 else f"{po['name']}-L{idx}"
            poline_to_dw_poid[ln["id"]] = dw_po_id
            po_name_to_first_dw_poid.setdefault(po["name"], dw_po_id)

            dist = ln.get("analytic_distribution") or {}
            cc_code = default_cc_code
            if isinstance(dist, dict) and dist:
                first_key = str(next(iter(dist.keys()))).split(",")[0].strip()
                cc_code = analytic_id_to_code.get(first_key, default_cc_code)

            prod_id = ln["product_id"][0]
            if prod_id not in prod_id_to_code:
                m_code = f"MAT-ODOO-{prod_id:03d}"
                prod_id_to_code[prod_id] = m_code
                raw_materials.append((m_code, ln["product_id"][1], "General", "EA", float(ln["price_unit"]), v_code))
            m_code = prod_id_to_code[prod_id]

            raw_purchase_orders.append((
                dw_po_id,
                po_date,
                planned_date,
                v_code,
                cc_code,
                m_code,
                int(round(float(ln["product_qty"]))),
                round(float(ln["price_unit"]), 2),
                po_status,
                buyer_name,
                wh_city,
            ))

    # 6. Validated Warehouse Goods Receipts (stock.picking state = 'done')
    pickings = odoo.search_read(
        "stock.picking",
        [["state", "=", "done"], ["picking_type_code", "=", "incoming"]],
        ["id", "name", "date_done", "origin", "note", "picking_type_id"],
    )
    pick_map = {pk["id"]: pk for pk in pickings}
    stock_moves = odoo.search_read(
        "stock.move",
        [["picking_id", "in", list(pick_map.keys())], ["state", "=", "done"]],
        ["id", "picking_id", "purchase_line_id", "quantity"],
    )

    raw_goods_receipts: list[tuple[Any, ...]] = []
    for idx, mv in enumerate(stock_moves, start=1):
        pk = pick_map[mv["picking_id"][0]]
        origin_str = str(pk.get("origin") or "")
        note_text = re.sub(r"<[^>]+>", "", str(pk.get("note") or "")).strip()
        m_dmg = re.search(r"(\d+)\s+units?\s+damaged", note_text, re.IGNORECASE)
        damaged_qty = int(m_dmg.group(1)) if m_dmg else 0

        dw_po_id = None
        if mv.get("purchase_line_id"):
            dw_po_id = poline_to_dw_poid.get(mv["purchase_line_id"][0])
        if not dw_po_id:
            po_base = origin_str.split("|")[0].strip()
            dw_po_id = po_name_to_first_dw_poid.get(po_base)
        if not dw_po_id:
            continue

        grn_id = pk["name"] if len(stock_moves) == 1 or idx == 1 else f"{pk['name']}-{mv['id']}"
        # Ensure grn_id uniqueness across multi-move pickings
        if any(r[0] == grn_id for r in raw_goods_receipts):
            grn_id = f"{pk['name']}-M{mv['id']}"

        r_date = str(pk.get("date_done") or "2026-11-01")[:10]
        wh_city = ptype_to_city.get(pk["picking_type_id"][0], "Dammam") if pk.get("picking_type_id") else "Dammam"
        raw_goods_receipts.append((
            grn_id,
            dw_po_id,
            r_date,
            int(round(float(mv["quantity"]))),
            damaged_qty,
            wh_city,
        ))

    # 7. Posted Vendor Bills & Reconciled Payments
    bills = odoo.search_read(
        "account.move",
        [["move_type", "=", "in_invoice"], ["state", "=", "posted"]],
        [
            "id", "name", "ref", "partner_id", "invoice_origin",
            "invoice_date", "invoice_date_due", "payment_state",
            "invoice_payments_widget",
        ],
    )
    bill_lines = odoo.search_read(
        "account.move.line",
        [["move_id", "in", [b["id"] for b in bills]], ["display_type", "=", "product"]],
        ["id", "move_id", "product_id", "quantity", "price_unit", "price_subtotal", "price_total", "purchase_line_id"],
    )
    blines_by_bill: dict[int, list[dict[str, Any]]] = {}
    for bl in bill_lines:
        blines_by_bill.setdefault(bl["move_id"][0], []).append(bl)

    raw_vendor_invoices: list[tuple[Any, ...]] = []
    raw_payments: list[tuple[Any, ...]] = []

    for b in bills:
        b_lines = blines_by_bill.get(b["id"], [])
        if not b_lines:
            continue
        v_code = partner_id_to_code.get(b["partner_id"][0], default_vendor_code)
        inv_date = str(b.get("invoice_date") or "2026-11-15")[:10]
        due_date = str(b.get("invoice_date_due") or inv_date)[:10]
        active_months.add(inv_date[:7])
        v_ref = (b.get("ref") or b["name"]).strip()
        origin_po = str(b.get("invoice_origin") or "").strip()

        created_inv_ids: list[tuple[str, float]] = []
        for idx, bl in enumerate(b_lines, start=1):
            dw_po_id = None
            if bl.get("purchase_line_id"):
                dw_po_id = poline_to_dw_poid.get(bl["purchase_line_id"][0])
            if not dw_po_id and origin_po:
                dw_po_id = po_name_to_first_dw_poid.get(origin_po)
            if not dw_po_id:
                continue

            inv_id = b["name"] if len(b_lines) == 1 else f"{b['name']}-L{idx}"
            qty = int(round(float(bl["quantity"])))
            unit_p = round(float(bl["price_unit"]), 2)
            net_sar = round(float(bl["price_subtotal"]), 2)
            gross_sar = round(float(bl["price_total"]), 2)
            vat_sar = round(gross_sar - net_sar, 2)

            raw_vendor_invoices.append((
                inv_id,
                v_ref,
                dw_po_id,
                v_code,
                inv_date,
                due_date,
                qty,
                unit_p,
                net_sar,
                vat_sar,
            ))
            created_inv_ids.append((inv_id, gross_sar))

        # Extract reconciled Odoo payments for this bill
        if b.get("payment_state") in ("paid", "in_payment", "partial") and created_inv_ids:
            pay_date = inv_date
            paid_total = sum(g for _, g in created_inv_ids)
            widget = b.get("invoice_payments_widget")
            if isinstance(widget, str):
                try:
                    widget = json.loads(widget)
                except Exception:
                    widget = None
            if isinstance(widget, dict) and widget.get("content"):
                first_p = widget["content"][0]
                pay_date = str(first_p.get("date") or inv_date)[:10]
                paid_total = round(sum(float(x.get("amount", 0.0)) for x in widget["content"]), 2)

            first_inv_id = created_inv_ids[0][0]
            raw_payments.append((
                f"PAY-ODOO-{b['id']:04d}",
                first_inv_id,
                pay_date,
                paid_total,
                0.00,
                "Bank Transfer (SAR)",
            ))

    # 8. Monthly Cost Center Budgets across all active fiscal months
    raw_budgets: list[tuple[Any, ...]] = []
    for month_str in sorted(active_months):
        for cc_code, _, annual_sar in raw_cost_centers:
            monthly_sar = round(float(annual_sar) / 12.0, 2)
            b_id = f"BDG-{month_str}-{cc_code}"
            raw_budgets.append((b_id, month_str, cc_code, monthly_sar))

    return {
        "bronze.raw_vendors": raw_vendors,
        "bronze.raw_cost_centers": raw_cost_centers,
        "bronze.raw_materials": raw_materials,
        "bronze.raw_budgets": raw_budgets,
        "bronze.raw_purchase_orders": raw_purchase_orders,
        "bronze.raw_goods_receipts": raw_goods_receipts,
        "bronze.raw_vendor_invoices": raw_vendor_invoices,
        "bronze.raw_payments": raw_payments,
    }


def load_and_run_medallion(
    host: str,
    port: int,
    user: str,
    password: str,
    dbname: str,
    payload: dict[str, list[tuple[Any, ...]]],
) -> None:
    ensure_dw_database(host, port, user, password, dbname)
    conn = psycopg2.connect(host=host, port=port, user=user, password=password, dbname=dbname)
    lines: list[str] = []

    def log(msg: str = "") -> None:
        print(msg)
        lines.append(msg)

    try:
        with conn.cursor() as cur:
            log("=== PHASE 1: ODOO 17 XML-RPC -> POSTGRESQL BRONZE INGESTION ===")
            cur.execute((SQL_DIR / "01_bronze_schema.sql").read_text(encoding="utf-8"))
            for table_name, rows in payload.items():
                if rows:
                    execute_values(cur, f"INSERT INTO {table_name} VALUES %s;", rows)
                log(f"Loaded {table_name:30s} -> {len(rows):4d} live Odoo rows")

            log("\n=== PHASE 2 & 3: SILVER CLEANING & GOLD 3-WAY MATCH MARTS ===")
            cur.execute((SQL_DIR / "02_silver_cleaning.sql").read_text(encoding="utf-8"))
            cur.execute((SQL_DIR / "03_gold_p2p_marts.sql").read_text(encoding="utf-8"))
        conn.commit()
        log("Committed Bronze -> Silver -> Gold layers in isolated database: " + dbname + "\n")

        audit_sql = (SQL_DIR / "04_audit_and_reconciliation.sql").read_text(encoding="utf-8")
        queries = [stmt.strip() for stmt in audit_sql.split(";") if stmt.strip()]
        titles = [
            "AUTOMATED DATA QUALITY & RECONCILIATION CHECKS (LIVE ODOO 17 DATA)",
            "3-WAY MATCH AUDIT BREAKDOWN (ODOO PO vs. WAREHOUSE GRN vs. VENDOR BILL)",
            "AP AGING WORKING CAPITAL SUMMARY (AS-OF 2026-12-09)",
            "TOP VENDORS BY FINANCIAL EXCEPTION EXPOSURE",
            "COST CENTER BUDGET VS. ACTUAL ODOO SPEND",
        ]
        with conn.cursor() as cur:
            for title, stmt in zip(titles, queries):
                log(f"=== {title} ===")
                cur.execute(stmt)
                cols = [d[0] for d in cur.description]
                log(" | ".join(cols))
                log("-" * 86)
                for row in cur.fetchall():
                    log(" | ".join(str(x) for x in row))
                log()

        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")
        print(f"Saved verified live Odoo audit report to: {REPORT_PATH}")
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Extract live Odoo 17 P2P records into PostgreSQL Medallion DW.")
    parser.add_argument("--odoo-url", default=os.getenv("ODOO_URL", "http://localhost:8069"))
    parser.add_argument("--odoo-db", default=os.getenv("ODOO_DB", "gulf_industrial_odoo"))
    parser.add_argument("--odoo-user", default=os.getenv("ODOO_USER", "admin"))
    parser.add_argument("--odoo-password", default=os.getenv("ODOO_PASSWORD", "admin"))
    parser.add_argument("--dw-host", default=os.getenv("ODOO_DW_HOST", "127.0.0.1"))
    parser.add_argument("--dw-port", type=int, default=int(os.getenv("ODOO_DW_PORT", "5440")))
    parser.add_argument("--dw-user", default=os.getenv("ODOO_DW_USER", "odoo"))
    parser.add_argument("--dw-password", default=os.getenv("ODOO_DW_PASSWORD", "odoo_gulf_p2p"))
    parser.add_argument("--dw-dbname", default=os.getenv("ODOO_DW_DB", "gulf_erp_odoo_dw"))
    args = parser.parse_args()

    extractor = OdooExtractor(args.odoo_url, args.odoo_db, args.odoo_user, args.odoo_password)
    payload = extract_from_odoo(extractor)
    load_and_run_medallion(
        args.dw_host, args.dw_port, args.dw_user, args.dw_password, args.dw_dbname, payload
    )


if __name__ == "__main__":
    main()
