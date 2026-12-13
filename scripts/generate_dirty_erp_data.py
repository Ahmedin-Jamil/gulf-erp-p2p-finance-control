"""Generate realistic, intentionally dirty SAP-style Procure-to-Pay (P2P) ERP data.

Creates ~5,500+ raw rows across 8 CSV files in `data/raw/` for Gulf Industrial Supply Co.
(FY 2025-01 through 2026-11, as-of date 2026-12-09), including controlled anomalies for
Bronze -> Silver cleaning and Gold 3-Way Match / AP Aging / Budget Variance audits:
  - Whitespace, casing inconsistencies, and city spelling drift
  - Mixed date formats (YYYY-MM-DD, DD/MM/YYYY, YYYY/MM/DD)
  - Exact duplicate export rows in Purchase Orders
  - ~4% Unapproved POs with downstream invoices
  - Short deliveries & missing GRNs concentrated in Probation/high-risk vendors
  - Vendor price overcharges (+8% to +25% above PO unit price)
  - Duplicate vendor invoice billing attempts on the same PO
  - Unpaid & overdue invoices spanning Current, 1-30, 31-60, and 61-90+ days
  - Realistic department budgets (~ -8% under budget to +16% over budget)
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20261209
AS_OF_DATE = date(2026, 12, 9)
START_DATE = date(2025, 1, 1)
END_DATE = date(2026, 11, 24)

BASE_DIR = Path(__file__).resolve().parent.parent
RAW_DIR = BASE_DIR / "data" / "raw"

# (cost_center_id, name, po_selection_weight, budget_tightness_multiplier)
# tightness > 1.0 gives healthy under-budget cushion; < 0.90 creates genuine overruns
COST_CENTERS = [
    ("CC-100", "Plant Operations", 0.28, 1.07),
    ("CC-200", "Maintenance & MRO", 0.24, 0.86),
    ("CC-300", "Warehouse & Logistics", 0.16, 1.03),
    ("CC-400", "HSE & Safety", 0.10, 0.88),
    ("CC-500", "IT & Automation", 0.12, 1.09),
    ("CC-600", "Facilities & Fleet", 0.10, 0.98),
]

VENDORS = [
    ("VND-001", "Al-Majd Industrial Piping Co.", "Dammam", "Saudi Arabia", 30, 0.02, "Strategic", "300112233400003"),
    ("VND-002", "Arabian Gulf Valves & Fittings", "Jubail", "Saudi Arabia", 45, 0.02, "Strategic", "300223344500003"),
    ("VND-003", "Riyadh Power & Controls Ltd.", "Riyadh", "Saudi Arabia", 30, 0.00, "Strategic", "300334455600003"),
    ("VND-004", "Jeddah Safety & PPE Trading", "Jeddah", "Saudi Arabia", 30, 0.02, "Approved", "300445566700003"),
    ("VND-005", "Eastern Province Hydraulics", "Dammam", "Saudi Arabia", 45, 0.00, "Approved", "300556677800003"),
    ("VND-006", "Desert Horizon Heavy Parts", "Riyadh", "Saudi Arabia", 60, 0.00, "Probation", "300667788900003"),
    ("VND-007", "RedSea Automation & Sensors", "Jeddah", "Saudi Arabia", 30, 0.02, "Approved", "300778899000003"),
    ("VND-008", "Najd Packaging & Consumables", "Riyadh", "Saudi Arabia", 15, 0.00, "Approved", "300889900100003"),
    ("VND-009", "Emirates Steel & Flanges LLC", "Dubai", "UAE", 45, 0.02, "Strategic", "100990011200003"),
    ("VND-010", "Sinochem Industrial Imports", "Shanghai", "China", 60, 0.00, "Probation", "900112233400001"),
    ("VND-011", "Qassim Bearings & Fasteners", "Riyadh", "Saudi Arabia", 30, 0.00, "Approved", "301122334400003"),
    ("VND-012", "Rheinland Precision Pumps GmbH", "Hamburg", "Germany", 45, 0.02, "Strategic", "DE812345678"),
    ("VND-013", "Yanbu Marine & Industrial Supply", "Jeddah", "Saudi Arabia", 30, 0.00, "Approved", "301344556600003"),
    ("VND-014", "Jubail Electro-Mechanical Corp.", "Jubail", "Saudi Arabia", 45, 0.02, "Approved", "301455667700003"),
    ("VND-015", "Deccan Valve Works Pvt.", "Pune", "India", 60, 0.00, "Probation", "IN27AABCU9603R1"),
    ("VND-016", "Hejaz Logistics Hardware Co.", "Jeddah", "Saudi Arabia", 30, 0.00, "Approved", "301677889900003"),
]

# Probation vendors most prone to overcharges, short deliveries, and duplicate billing
HIGH_RISK_VENDORS = {"VND-006", "VND-010", "VND-015"}

MATERIALS = [
    ("MAT-101", "Carbon Steel Gate Valve 4-Inch", "Piping & Valves", "EA", 1450.0, "VND-001"),
    ("MAT-102", "Seamless Schedule-80 Pipe 6m", "Piping & Valves", "M", 420.0, "VND-001"),
    ("MAT-103", "Stainless Check Valve 2-Inch", "Piping & Valves", "EA", 890.0, "VND-002"),
    ("MAT-104", "Forged Weld-Neck Flange DN100", "Piping & Valves", "EA", 310.0, "VND-009"),
    ("MAT-105", "High-Pressure Butterfly Valve", "Piping & Valves", "EA", 1980.0, "VND-015"),
    ("MAT-106", "Duplex Gasket Kit ANSI 300", "Piping & Valves", "SET", 165.0, "VND-002"),
    ("MAT-201", "Industrial PLC I/O Module 24VDC", "Electrical & Controls", "EA", 2650.0, "VND-003"),
    ("MAT-202", "Variable Frequency Drive 15kW", "Electrical & Controls", "EA", 4800.0, "VND-003"),
    ("MAT-203", "Pressure Transmitter 4-20mA", "Electrical & Controls", "EA", 1320.0, "VND-007"),
    ("MAT-204", "Explosion-Proof Junction Box", "Electrical & Controls", "EA", 540.0, "VND-014"),
    ("MAT-205", "Armored Control Cable 100m", "Electrical & Controls", "ROLL", 1180.0, "VND-014"),
    ("MAT-206", "Ultrasonic Flow Sensor DN80", "Electrical & Controls", "EA", 3450.0, "VND-007"),
    ("MAT-301", "Fire-Retardant Coverall Class-2", "PPE & Safety", "EA", 215.0, "VND-004"),
    ("MAT-302", "H2S Portable Gas Detector", "PPE & Safety", "EA", 1850.0, "VND-004"),
    ("MAT-303", "Steel-Toe Safety Boot S3", "PPE & Safety", "PAIR", 290.0, "VND-013"),
    ("MAT-304", "Full-Face Respirator Cartridge Pack", "PPE & Safety", "BOX", 460.0, "VND-004"),
    ("MAT-305", "Lockout Tagout Master Station", "PPE & Safety", "KIT", 780.0, "VND-016"),
    ("MAT-401", "Hydraulic Gear Pump 45cc", "Hydraulic Spare Parts", "EA", 3150.0, "VND-005"),
    ("MAT-402", "High-Pressure Hydraulic Hose 2m", "Hydraulic Spare Parts", "EA", 380.0, "VND-005"),
    ("MAT-403", "Centrifugal Seal Assembly", "Hydraulic Spare Parts", "SET", 2420.0, "VND-012"),
    ("MAT-404", "Heavy-Duty Spherical Bearing", "Hydraulic Spare Parts", "EA", 640.0, "VND-011"),
    ("MAT-405", "Pneumatic Actuator Double-Acting", "Hydraulic Spare Parts", "EA", 2290.0, "VND-012"),
    ("MAT-406", "Aftermarket Compressor Filter Kit", "Hydraulic Spare Parts", "KIT", 1420.0, "VND-006"),
    ("MAT-407", "Cast Iron Valve Housing Blank", "Hydraulic Spare Parts", "EA", 1680.0, "VND-010"),
    ("MAT-501", "Heavy-Duty Pallet Wrap 20um", "Packaging & Consumables", "CASE", 195.0, "VND-008"),
    ("MAT-502", "Industrial Synthetic Gear Oil 20L", "Packaging & Consumables", "DRUM", 680.0, "VND-013"),
    ("MAT-503", "Steel Strapping Coil 19mm", "Packaging & Consumables", "COIL", 245.0, "VND-008"),
    ("MAT-504", "Thermal Barcode Labels (5000/Roll)", "Packaging & Consumables", "BOX", 140.0, "VND-016"),
    ("MAT-505", "Corrosion Inhibitor Spray (12-Pack)", "Packaging & Consumables", "CASE", 980.0, "VND-010"),
    ("MAT-506", "Grease Cartridge Lithium EP2 (24/Box)", "Packaging & Consumables", "BOX", 1120.0, "VND-006"),
]

BUYERS = ["Tariq Al-Qahtani", "Lama Al-Ghamdi", "Omar Al-Harbi", "Huda Al-Shehri", "Faisal Al-Dosari"]
CITIES_CLEAN = ["Dammam", "Jubail", "Riyadh", "Jeddah"]
CITY_TYPOS = {
    "Dammam": ["Dammam", "dammam ", " Damam", "DAMMAM"],
    "Jubail": ["Jubail", "jubail", " Al-Jubail ", "JUBAIL"],
    "Riyadh": ["Riyadh", "riyadh ", " Ryadh", "RIYADH"],
    "Jeddah": ["Jeddah", " jeddah", "Jiddah", "JEDDAH"],
}


def messy_date(d: date, rng: random.Random) -> str:
    roll = rng.random()
    if roll < 0.82:
        return d.strftime("%Y-%m-%d")
    if roll < 0.92:
        return d.strftime("%d/%m/%Y")
    return d.strftime("%Y/%m/%d")


def messy_text(val: str, rng: random.Random) -> str:
    roll = rng.random()
    if roll < 0.72:
        return val
    if roll < 0.85:
        return f"  {val.lower()} "
    if roll < 0.94:
        return val.upper()
    return f"{val}  "


def messy_city(city: str, rng: random.Random) -> str:
    if city not in CITY_TYPOS:
        return messy_text(city, rng)
    return rng.choice(CITY_TYPOS[city]) if rng.random() < 0.28 else city


def main() -> None:
    rng = random.Random(SEED)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    vendor_map = {v[0]: v for v in VENDORS}
    material_map = {m[0]: m for m in MATERIALS}
    material_ids = [m[0] for m in MATERIALS]
    cc_ids = [c[0] for c in COST_CENTERS]
    cc_weights = [c[2] for c in COST_CENTERS]
    cc_tightness = {c[0]: c[3] for c in COST_CENTERS}

    # 1. Vendors
    vendor_rows = []
    for vid, vname, city, country, terms, disc, tier, tax_id in VENDORS:
        vendor_rows.append([
            vid,
            messy_text(vname, rng),
            messy_city(city, rng),
            country,
            terms,
            disc,
            tier,
            tax_id,
        ])

    # 2. Materials
    mat_rows = [[mid, mname, mgrp, uom, cost, pv] for mid, mname, mgrp, uom, cost, pv in MATERIALS]

    # 3. Purchase Orders, Goods Receipts, Vendor Invoices, Payments
    po_rows = []
    grn_rows = []
    inv_rows = []
    pay_rows = []

    # Track monthly valid invoiced spend per (YYYY-MM, cost_center_id) to calibrate realistic budgets
    monthly_cc_spend: dict[tuple[str, str], float] = {}

    total_days = (END_DATE - START_DATE).days
    num_pos = 1400
    grn_seq = 1
    inv_seq = 1
    pay_seq = 1

    for i in range(1, num_pos + 1):
        po_date = START_DATE + timedelta(days=rng.randint(0, total_days))
        po_id = f"PO-{po_date.year}-{i:04d}"

        mat_id = rng.choice(material_ids)
        _, _, _, _, std_cost, pref_vendor = material_map[mat_id]
        # 80% preferred vendor, 20% alternate vendor (higher chance of spot Probation vendor for MRO & HSE)
        cc_id = rng.choices(cc_ids, weights=cc_weights, k=1)[0]
        if rng.random() < 0.78:
            vendor_id = pref_vendor
        elif cc_id in ("CC-200", "CC-400") and rng.random() < 0.50:
            vendor_id = rng.choice(list(HIGH_RISK_VENDORS))
        else:
            vendor_id = rng.choice(VENDORS)[0]

        _, _, _, v_country, pay_terms, early_disc, v_tier, _ = vendor_map[vendor_id]
        is_probation = vendor_id in HIGH_RISK_VENDORS
        is_strategic = v_tier == "Strategic"

        qty = rng.randint(2, 35)
        po_unit_price = round(std_cost * rng.uniform(0.96, 1.05), 2)
        lead_days = 18 if v_country in ("China", "Germany", "India") else rng.randint(3, 8)
        promised_date = po_date + timedelta(days=lead_days)
        wh_city = rng.choice(CITIES_CLEAN)
        buyer = rng.choice(BUYERS)

        # Unapproved POs occur mostly in urgent Maintenance/HSE spot orders or Probation vendors
        unapproved_prob = 0.08 if is_probation or cc_id in ("CC-200", "CC-400") else 0.02
        is_unapproved = rng.random() < unapproved_prob
        po_status = "Pending Approval" if is_unapproved else "Approved"

        po_row = [
            po_id,
            messy_date(po_date, rng),
            messy_date(promised_date, rng),
            vendor_id,
            cc_id,
            mat_id,
            qty,
            po_unit_price,
            po_status,
            buyer,
            messy_city(wh_city, rng),
        ]
        po_rows.append(po_row)

        if rng.random() < 0.018:
            po_rows.append(list(po_row))

        if is_unapproved and rng.random() < 0.25:
            continue

        # Goods Receipt: ~4% missing GRN on Probation vs ~1% elsewhere
        missing_grn_prob = 0.055 if is_probation else 0.01
        has_grn = rng.random() >= missing_grn_prob
        received_qty = 0
        receipt_date = promised_date
        if has_grn:
            slip_days = rng.randint(3, 10) if is_probation or rng.random() < 0.20 else rng.randint(-1, 2)
            receipt_date = min(date(2026, 11, 27), max(po_date + timedelta(days=1), promised_date + timedelta(days=slip_days)))
            short_prob = 0.16 if is_probation else (0.02 if is_strategic else 0.06)
            if rng.random() < short_prob and qty > 3:
                received_qty = max(1, int(qty * rng.uniform(0.55, 0.85)))
            else:
                received_qty = qty
            damaged_qty = rng.randint(1, max(1, received_qty // 5)) if (is_probation and rng.random() < 0.10) else 0
            grn_rows.append([
                f"GRN-{grn_seq:05d}",
                po_id,
                messy_date(receipt_date, rng),
                received_qty,
                damaged_qty,
                messy_city(wh_city, rng),
            ])
            grn_seq += 1
        elif rng.random() > 0.70:
            continue

        inv_date = min(date(2026, 11, 30), receipt_date + timedelta(days=rng.randint(1, 5)))
        due_date = inv_date + timedelta(days=pay_terms)

        # Strategic vendors rarely overcharge (~2%), Probation vendors frequently overcharge (~28%)
        overcharge_prob = 0.28 if is_probation else (0.015 if is_strategic else 0.04)
        if rng.random() < overcharge_prob:
            inv_unit_price = round(po_unit_price * rng.uniform(1.08, 1.26), 2)
        else:
            inv_unit_price = po_unit_price

        if has_grn and received_qty < qty and rng.random() < 0.70:
            billed_qty = qty
        elif not has_grn:
            billed_qty = qty
        else:
            billed_qty = received_qty if has_grn else qty

        inv_amount = round(billed_qty * inv_unit_price, 2)
        vat_amount = round(inv_amount * 0.15, 2)
        vendor_ref = f"SUP-{vendor_id[-3:]}-{inv_date.strftime('%y%m')}-{i:04d}"

        inv_id = f"INV-{inv_seq:05d}"
        inv_seq += 1
        inv_rows.append([
            inv_id,
            vendor_ref,
            po_id,
            vendor_id,
            messy_date(inv_date, rng),
            messy_date(due_date, rng),
            billed_qty,
            inv_unit_price,
            inv_amount,
            vat_amount,
        ])

        ym_key = (inv_date.strftime("%Y-%m"), cc_id)
        monthly_cc_spend[ym_key] = monthly_cc_spend.get(ym_key, 0.0) + inv_amount

        # Duplicate Vendor Invoice attempts concentrated heavily on Probation/Approved
        dup_prob = 0.055 if is_probation else (0.008 if is_strategic else 0.015)
        if rng.random() < dup_prob:
            dup_inv_id = f"INV-{inv_seq:05d}"
            inv_seq += 1
            dup_date = min(date(2026, 11, 30), inv_date + timedelta(days=rng.randint(2, 9)))
            inv_rows.append([
                dup_inv_id,
                vendor_ref,
                po_id,
                vendor_id,
                messy_date(dup_date, rng),
                messy_date(dup_date + timedelta(days=pay_terms), rng),
                billed_qty,
                inv_unit_price,
                inv_amount,
                vat_amount,
            ])

        is_disputed = (abs(inv_unit_price - po_unit_price) > 0.01) or (billed_qty != received_qty) or is_unapproved
        days_since_due = (AS_OF_DATE - due_date).days
        leave_unpaid = (
            (inv_date >= date(2026, 10, 15) and rng.random() < 0.55)
            or (is_disputed and rng.random() < 0.45)
            or (0 < days_since_due <= 95 and rng.random() < 0.18)
        )
        if leave_unpaid:
            continue

        if early_disc > 0 and rng.random() < 0.42:
            pay_offset = rng.randint(4, 10)
            disc_taken = round(inv_amount * early_disc, 2)
        else:
            pay_offset = max(11, pay_terms + rng.randint(-5, 22))
            disc_taken = 0.0

        pay_date = inv_date + timedelta(days=pay_offset)
        if pay_date > AS_OF_DATE:
            continue

        paid_sar = round(inv_amount + vat_amount - disc_taken, 2)
        method = rng.choice(["SARIE Wire", "SADAD B2B", "LC Settlement"])
        pay_rows.append([
            f"PAY-{pay_seq:05d}",
            inv_id,
            messy_date(pay_date, rng),
            paid_sar,
            disc_taken,
            method,
        ])
        pay_seq += 1

    # 4. Calibrate Realistic Monthly Budgets & Cost Center Baselines from Expected Spend
    # Smooth average monthly spend per cost center multiplied by cost-center tightness factor
    cc_avg_monthly: dict[str, float] = {}
    for cid in cc_ids:
        vals = [v for (ym, c), v in monthly_cc_spend.items() if c == cid]
        cc_avg_monthly[cid] = sum(vals) / max(1, len(vals))

    cc_rows = [
        [cid, cname, round(cc_avg_monthly[cid] * cc_tightness[cid] * 12, 2)]
        for cid, cname, _, _ in COST_CENTERS
    ]

    budget_rows = []
    b_seq = 1
    for yr in (2025, 2026):
        max_m = 12 if yr == 2025 else 11
        for mo in range(1, max_m + 1):
            ym = f"{yr}-{mo:02d}"
            season_factor = 1.06 if mo in (3, 4, 10, 11) else (0.95 if mo in (7, 8) else 1.0)
            for cid, _, _, tight in COST_CENTERS:
                actual_this_mo = monthly_cc_spend.get((ym, cid), cc_avg_monthly[cid])
                # Blend actual monthly cadence + steady baseline so variance sits realistically around +/- 5-18%
                anchor = 0.35 * actual_this_mo + 0.65 * (cc_avg_monthly[cid] * season_factor)
                monthly_b = round(anchor * tight * rng.uniform(0.96, 1.04), 2)
                budget_rows.append([f"BDG-{b_seq:04d}", ym, cid, monthly_b])
                b_seq += 1

    files = {
        "raw_vendors.csv": (
            ["vendor_id", "vendor_name", "city", "country", "payment_terms_days", "early_discount_pct", "vendor_tier", "tax_id"],
            vendor_rows,
        ),
        "raw_cost_centers.csv": (
            ["cost_center_id", "cost_center_name", "annual_budget_baseline_sar"],
            cc_rows,
        ),
        "raw_materials.csv": (
            ["material_id", "material_name", "material_group", "uom", "standard_unit_cost_sar", "preferred_vendor_id"],
            mat_rows,
        ),
        "raw_budgets.csv": (
            ["budget_id", "fiscal_month", "cost_center_id", "budget_sar"],
            budget_rows,
        ),
        "raw_purchase_orders.csv": (
            ["po_id", "po_date", "promised_delivery_date", "vendor_id", "cost_center_id", "material_id", "ordered_qty", "po_unit_price_sar", "po_status", "buyer_name", "warehouse_city"],
            po_rows,
        ),
        "raw_goods_receipts.csv": (
            ["grn_id", "po_id", "receipt_date", "received_qty", "damaged_qty", "warehouse_city"],
            grn_rows,
        ),
        "raw_vendor_invoices.csv": (
            ["invoice_id", "vendor_invoice_ref", "po_id", "vendor_id", "invoice_date", "due_date", "billed_qty", "invoice_unit_price_sar", "invoice_net_sar", "vat_sar"],
            inv_rows,
        ),
        "raw_payments.csv": (
            ["payment_id", "invoice_id", "payment_date", "paid_amount_sar", "discount_taken_sar", "payment_method"],
            pay_rows,
        ),
    }

    total_rows = 0
    for fname, (headers, rows) in files.items():
        fpath = RAW_DIR / fname
        with fpath.open("w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            writer.writerows(rows)
        total_rows += len(rows)
        print(f"{fname:28s} -> {len(rows):5d} rows")

    print(f"\nTotal generated raw ERP rows: {total_rows}")


if __name__ == "__main__":
    main()
