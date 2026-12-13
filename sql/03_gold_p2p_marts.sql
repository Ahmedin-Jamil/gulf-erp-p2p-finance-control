-- Phase 3: Gold Layer (Kimball Dimensions & Enterprise ERP P2P Analytics Marts)
-- Power BI connects directly to `gold.*` for clean Star Schema + Role-Playing Date modeling.

CREATE SCHEMA IF NOT EXISTS gold;

DROP TABLE IF EXISTS gold.mart_budget_variance CASCADE;
DROP TABLE IF EXISTS gold.mart_ap_aging CASCADE;
DROP TABLE IF EXISTS gold.mart_three_way_match CASCADE;
DROP TABLE IF EXISTS gold.dim_materials CASCADE;
DROP TABLE IF EXISTS gold.dim_cost_centers CASCADE;
DROP TABLE IF EXISTS gold.dim_vendors CASCADE;
DROP TABLE IF EXISTS gold.dim_date CASCADE;

-- 1. Conformed Date Dimension (Covers FY 2025 - FY 2026)
CREATE TABLE gold.dim_date (
    date_key    DATE PRIMARY KEY,
    year        INTEGER NOT NULL,
    quarter     TEXT NOT NULL,
    month_num   INTEGER NOT NULL,
    month_name  TEXT NOT NULL,
    year_month  TEXT NOT NULL,
    month_start DATE NOT NULL
);

INSERT INTO gold.dim_date
SELECT
    d::DATE AS date_key,
    EXTRACT(YEAR FROM d)::INTEGER AS year,
    'Q' || EXTRACT(QUARTER FROM d)::INTEGER::TEXT AS quarter,
    EXTRACT(MONTH FROM d)::INTEGER AS month_num,
    TO_CHAR(d, 'Mon') AS month_name,
    TO_CHAR(d, 'YYYY-MM') AS year_month,
    DATE_TRUNC('month', d)::DATE AS month_start
FROM GENERATE_SERIES(DATE '2025-01-01', DATE '2026-12-31', INTERVAL '1 day') AS d;

-- 2. Conformed Dimensions mirrored cleanly from Silver
CREATE TABLE gold.dim_vendors AS
SELECT * FROM silver.dim_vendors;
ALTER TABLE gold.dim_vendors ADD PRIMARY KEY (vendor_id);

CREATE TABLE gold.dim_cost_centers AS
SELECT * FROM silver.dim_cost_centers;
ALTER TABLE gold.dim_cost_centers ADD PRIMARY KEY (cost_center_id);

CREATE TABLE gold.dim_materials AS
SELECT * FROM silver.dim_materials;
ALTER TABLE gold.dim_materials ADD PRIMARY KEY (material_id);

-- 3. Mart 1: 3-Way Match Audit (PO vs. Goods Receipt vs. Vendor Invoice + Payment Status)
CREATE TABLE gold.mart_three_way_match AS
WITH grn_agg AS (
    SELECT
        po_id,
        MIN(grn_id) AS grn_id,
        MIN(receipt_date) AS receipt_date,
        SUM(received_qty) AS received_qty,
        SUM(damaged_qty) AS damaged_qty,
        SUM(accepted_qty) AS accepted_qty
    FROM silver.fact_goods_receipts
    GROUP BY po_id
),
pay_agg AS (
    SELECT
        invoice_id,
        MIN(payment_id) AS payment_id,
        MIN(payment_date) AS payment_date,
        SUM(paid_amount_sar) AS paid_amount_sar,
        SUM(discount_taken_sar) AS discount_taken_sar
    FROM silver.fact_payments
    GROUP BY invoice_id
)
SELECT
    inv.invoice_id,
    inv.vendor_invoice_ref,
    inv.po_id,
    inv.vendor_id,
    po.cost_center_id,
    po.material_id,
    po.warehouse_city,
    po.buyer_name,
    po.po_date,
    po.promised_delivery_date,
    grn.grn_id,
    grn.receipt_date,
    inv.invoice_date,
    inv.due_date,
    pay.payment_id,
    pay.payment_date,
    -- Quantities & Unit Prices
    po.ordered_qty,
    COALESCE(grn.received_qty, 0) AS received_qty,
    COALESCE(grn.damaged_qty, 0) AS damaged_qty,
    inv.billed_qty,
    po.po_unit_price_sar,
    inv.invoice_unit_price_sar,
    po.po_total_sar,
    inv.invoice_net_sar,
    inv.vat_sar,
    inv.invoice_gross_sar,
    COALESCE(pay.paid_amount_sar, 0.00) AS paid_amount_sar,
    COALESCE(pay.discount_taken_sar, 0.00) AS discount_taken_sar,
    -- Control Flags
    po.is_approved AS po_is_approved,
    inv.is_duplicate_attempt,
    (grn.grn_id IS NULL) AS is_missing_grn,
    ((inv.invoice_unit_price_sar - po.po_unit_price_sar) > 0.01) AS has_price_overcharge,
    (inv.billed_qty > COALESCE(grn.received_qty, 0)) AS has_qty_variance,
    CASE
        WHEN grn.receipt_date IS NOT NULL
        THEN (grn.receipt_date - po.promised_delivery_date)
        ELSE NULL
    END AS delivery_slippage_days,
    -- Primary Mutually Exclusive Audit Classification
    CASE
        WHEN inv.is_duplicate_attempt THEN 'Duplicate Invoice'
        WHEN NOT po.is_approved THEN 'Unapproved PO'
        WHEN grn.grn_id IS NULL THEN 'Missing Goods Receipt'
        WHEN (inv.invoice_unit_price_sar - po.po_unit_price_sar) > 0.01
             AND inv.billed_qty > COALESCE(grn.received_qty, 0) THEN 'Price & Qty Variance'
        WHEN (inv.invoice_unit_price_sar - po.po_unit_price_sar) > 0.01 THEN 'Price Overcharge'
        WHEN inv.billed_qty > COALESCE(grn.received_qty, 0) THEN 'Quantity Variance'
        ELSE 'Clean 3-Way Match'
    END AS match_status,
    -- Exact Financial Risk / Blocked SAR Exposure
    CASE
        WHEN inv.is_duplicate_attempt OR NOT po.is_approved OR grn.grn_id IS NULL
            THEN inv.invoice_net_sar
        ELSE GREATEST(
            0.00,
            ROUND(
                (inv.billed_qty * inv.invoice_unit_price_sar)
                - (LEAST(inv.billed_qty, COALESCE(grn.received_qty, 0)) * LEAST(inv.invoice_unit_price_sar, po.po_unit_price_sar)),
                2
            )
        )
    END AS blocked_risk_sar,
    -- Operational Payment State
    CASE
        WHEN inv.is_duplicate_attempt THEN 'Blocked Duplicate'
        WHEN pay.payment_id IS NOT NULL THEN 'Paid'
        ELSE 'Open Payable'
    END AS payment_status
FROM silver.fact_vendor_invoices inv
INNER JOIN silver.fact_purchase_orders po ON inv.po_id = po.po_id
LEFT JOIN grn_agg grn ON po.po_id = grn.po_id
LEFT JOIN pay_agg pay ON inv.invoice_id = pay.invoice_id;

ALTER TABLE gold.mart_three_way_match ADD PRIMARY KEY (invoice_id);

-- 4. Mart 2: Accounts Payable (AP) Aging & Working Capital Control (As-Of 2026-12-09)
CREATE TABLE gold.mart_ap_aging AS
SELECT
    m.invoice_id,
    m.vendor_invoice_ref,
    m.po_id,
    m.vendor_id,
    m.cost_center_id,
    m.invoice_date,
    m.due_date,
    DATE '2026-12-09' AS as_of_date,
    (DATE '2026-12-09' - m.due_date) AS days_overdue,
    CASE
        WHEN (DATE '2026-12-09' - m.due_date) <= 0 THEN 'Current'
        WHEN (DATE '2026-12-09' - m.due_date) BETWEEN 1 AND 30 THEN '1-30 Days'
        WHEN (DATE '2026-12-09' - m.due_date) BETWEEN 31 AND 60 THEN '31-60 Days'
        ELSE '61-90+ Days'
    END AS aging_bucket,
    CASE
        WHEN (DATE '2026-12-09' - m.due_date) <= 0 THEN 1
        WHEN (DATE '2026-12-09' - m.due_date) BETWEEN 1 AND 30 THEN 2
        WHEN (DATE '2026-12-09' - m.due_date) BETWEEN 31 AND 60 THEN 3
        ELSE 4
    END AS aging_sort_order,
    m.match_status,
    m.invoice_net_sar,
    m.vat_sar,
    m.invoice_gross_sar AS open_payable_sar,
    m.blocked_risk_sar,
    ROUND(m.invoice_net_sar * v.early_discount_pct, 2) AS missed_early_discount_sar
FROM gold.mart_three_way_match m
INNER JOIN gold.dim_vendors v ON m.vendor_id = v.vendor_id
WHERE m.payment_status = 'Open Payable';

ALTER TABLE gold.mart_ap_aging ADD PRIMARY KEY (invoice_id);

-- 5. Mart 3: Monthly Cost Center Spend vs. Budget Variance
CREATE TABLE gold.mart_budget_variance AS
WITH po_monthly AS (
    SELECT
        TO_CHAR(po_date, 'YYYY-MM') AS fiscal_month,
        cost_center_id,
        COUNT(*) AS total_pos,
        SUM(CASE WHEN is_approved THEN 1 ELSE 0 END) AS approved_pos,
        SUM(CASE WHEN NOT is_approved THEN 1 ELSE 0 END) AS unapproved_pos,
        ROUND(SUM(CASE WHEN is_approved THEN po_total_sar ELSE 0 END), 2) AS approved_po_commit_sar
    FROM silver.fact_purchase_orders
    GROUP BY TO_CHAR(po_date, 'YYYY-MM'), cost_center_id
),
inv_monthly AS (
    SELECT
        TO_CHAR(invoice_date, 'YYYY-MM') AS fiscal_month,
        cost_center_id,
        COUNT(*) AS valid_invoice_count,
        ROUND(SUM(invoice_net_sar), 2) AS actual_invoiced_net_sar,
        ROUND(SUM(blocked_risk_sar), 2) AS blocked_risk_sar
    FROM gold.mart_three_way_match
    WHERE NOT is_duplicate_attempt
    GROUP BY TO_CHAR(invoice_date, 'YYYY-MM'), cost_center_id
)
SELECT
    b.budget_id,
    b.fiscal_month,
    b.budget_month_date,
    b.cost_center_id,
    b.budget_sar,
    COALESCE(p.total_pos, 0) AS total_pos,
    COALESCE(p.approved_pos, 0) AS approved_pos,
    COALESCE(p.unapproved_pos, 0) AS unapproved_pos,
    COALESCE(p.approved_po_commit_sar, 0.00) AS approved_po_commit_sar,
    COALESCE(i.valid_invoice_count, 0) AS valid_invoice_count,
    COALESCE(i.actual_invoiced_net_sar, 0.00) AS actual_invoiced_net_sar,
    COALESCE(i.blocked_risk_sar, 0.00) AS blocked_risk_sar,
    ROUND(b.budget_sar - COALESCE(i.actual_invoiced_net_sar, 0.00), 2) AS budget_remaining_sar,
    ROUND(
        CASE WHEN b.budget_sar > 0
             THEN (COALESCE(i.actual_invoiced_net_sar, 0.00) - b.budget_sar) * 100.0 / b.budget_sar
             ELSE 0
        END,
        2
    ) AS variance_pct
FROM silver.fact_budgets b
LEFT JOIN po_monthly p
    ON b.fiscal_month = p.fiscal_month AND b.cost_center_id = p.cost_center_id
LEFT JOIN inv_monthly i
    ON b.fiscal_month = i.fiscal_month AND b.cost_center_id = i.cost_center_id;

ALTER TABLE gold.mart_budget_variance ADD PRIMARY KEY (budget_id);
