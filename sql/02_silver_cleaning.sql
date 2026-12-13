-- Phase 2: Silver Layer (Cleaned, Standardized, Deduplicated ERP P2P Tables)

CREATE SCHEMA IF NOT EXISTS silver;

-- Drop dependent tables first so re-runs are 100% idempotent
DROP TABLE IF EXISTS silver.fact_payments CASCADE;
DROP TABLE IF EXISTS silver.fact_vendor_invoices CASCADE;
DROP TABLE IF EXISTS silver.fact_goods_receipts CASCADE;
DROP TABLE IF EXISTS silver.fact_purchase_orders CASCADE;
DROP TABLE IF EXISTS silver.fact_budgets CASCADE;
DROP TABLE IF EXISTS silver.dim_materials CASCADE;
DROP TABLE IF EXISTS silver.dim_cost_centers CASCADE;
DROP TABLE IF EXISTS silver.dim_vendors CASCADE;

-- Helper 1: Parse mixed raw date strings safely (YYYY-MM-DD, DD/MM/YYYY, YYYY/MM/DD)
CREATE OR REPLACE FUNCTION silver.parse_mixed_date(raw_val TEXT)
RETURNS DATE
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE
        WHEN raw_val IS NULL OR BTRIM(raw_val) = '' THEN NULL
        WHEN BTRIM(raw_val) ~ '^\d{4}-\d{2}-\d{2}$' THEN TO_DATE(BTRIM(raw_val), 'YYYY-MM-DD')
        WHEN BTRIM(raw_val) ~ '^\d{2}/\d{2}/\d{4}$' THEN TO_DATE(BTRIM(raw_val), 'DD/MM/YYYY')
        WHEN BTRIM(raw_val) ~ '^\d{4}/\d{2}/\d{2}$' THEN TO_DATE(BTRIM(raw_val), 'YYYY/MM/DD')
        ELSE NULL
    END;
$$;

-- Helper 2: Standardize Saudi/GCC city spellings and whitespace
CREATE OR REPLACE FUNCTION silver.clean_city(raw_city TEXT)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT CASE LOWER(BTRIM(raw_city))
        WHEN 'jiddah' THEN 'Jeddah'
        WHEN 'jeddah' THEN 'Jeddah'
        WHEN 'damam' THEN 'Dammam'
        WHEN 'dammam' THEN 'Dammam'
        WHEN 'ryadh' THEN 'Riyadh'
        WHEN 'riyadh' THEN 'Riyadh'
        WHEN 'al-jubail' THEN 'Jubail'
        WHEN 'jubail' THEN 'Jubail'
        ELSE INITCAP(BTRIM(raw_city))
    END;
$$;

-- Helper 3: Normalize noisy vendor names while keeping legal acronyms tidy
CREATE OR REPLACE FUNCTION silver.clean_vendor_name(raw_name TEXT)
RETURNS TEXT
LANGUAGE SQL
IMMUTABLE
AS $$
    SELECT REGEXP_REPLACE(
        REGEXP_REPLACE(
            REGEXP_REPLACE(
                REGEXP_REPLACE(INITCAP(REGEXP_REPLACE(BTRIM(raw_name), '\s+', ' ', 'g')), '\mLlc\M', 'LLC', 'g'),
                '\mGmbh\M', 'GmbH', 'g'
            ),
            '\mPvt\M', 'Pvt', 'g'
        ),
        '\mPpe\M', 'PPE', 'g'
    );
$$;

-- 1. Vendors Dimension
CREATE TABLE silver.dim_vendors (
    vendor_id          TEXT PRIMARY KEY,
    vendor_name        TEXT NOT NULL,
    city               TEXT NOT NULL,
    country            TEXT NOT NULL,
    payment_terms_days INTEGER NOT NULL,
    early_discount_pct NUMERIC(6,4) NOT NULL,
    vendor_tier        TEXT NOT NULL,
    tax_id             TEXT NOT NULL
);

INSERT INTO silver.dim_vendors
SELECT DISTINCT
    BTRIM(vendor_id),
    silver.clean_vendor_name(vendor_name),
    silver.clean_city(city),
    BTRIM(country),
    payment_terms_days,
    early_discount_pct,
    BTRIM(vendor_tier),
    BTRIM(tax_id)
FROM bronze.raw_vendors;

-- 2. Cost Centers Dimension
CREATE TABLE silver.dim_cost_centers (
    cost_center_id             TEXT PRIMARY KEY,
    cost_center_name           TEXT NOT NULL,
    annual_budget_baseline_sar NUMERIC(14,2) NOT NULL
);

INSERT INTO silver.dim_cost_centers
SELECT DISTINCT
    BTRIM(cost_center_id),
    BTRIM(cost_center_name),
    annual_budget_baseline_sar
FROM bronze.raw_cost_centers;

-- 3. Materials Dimension
CREATE TABLE silver.dim_materials (
    material_id            TEXT PRIMARY KEY,
    material_name          TEXT NOT NULL,
    material_group         TEXT NOT NULL,
    uom                    TEXT NOT NULL,
    standard_unit_cost_sar NUMERIC(12,2) NOT NULL,
    preferred_vendor_id    TEXT NOT NULL REFERENCES silver.dim_vendors(vendor_id)
);

INSERT INTO silver.dim_materials
SELECT DISTINCT
    BTRIM(material_id),
    BTRIM(material_name),
    BTRIM(material_group),
    BTRIM(uom),
    standard_unit_cost_sar,
    BTRIM(preferred_vendor_id)
FROM bronze.raw_materials;

-- 4. Monthly Cost Center Budgets
CREATE TABLE silver.fact_budgets (
    budget_id         TEXT PRIMARY KEY,
    fiscal_month      TEXT NOT NULL,
    budget_month_date DATE NOT NULL,
    cost_center_id    TEXT NOT NULL REFERENCES silver.dim_cost_centers(cost_center_id),
    budget_sar        NUMERIC(14,2) NOT NULL
);

INSERT INTO silver.fact_budgets
SELECT
    BTRIM(budget_id),
    BTRIM(fiscal_month),
    TO_DATE(BTRIM(fiscal_month) || '-01', 'YYYY-MM-DD'),
    BTRIM(cost_center_id),
    budget_sar
FROM bronze.raw_budgets;

-- 5. Purchase Orders (Deduplicates raw ERP export repeats via ROW_NUMBER)
CREATE TABLE silver.fact_purchase_orders (
    po_id                   TEXT PRIMARY KEY,
    po_date                 DATE NOT NULL,
    promised_delivery_date  DATE NOT NULL,
    vendor_id               TEXT NOT NULL REFERENCES silver.dim_vendors(vendor_id),
    cost_center_id          TEXT NOT NULL REFERENCES silver.dim_cost_centers(cost_center_id),
    material_id             TEXT NOT NULL REFERENCES silver.dim_materials(material_id),
    ordered_qty             INTEGER NOT NULL,
    po_unit_price_sar       NUMERIC(12,2) NOT NULL,
    po_total_sar            NUMERIC(14,2) NOT NULL,
    po_status               TEXT NOT NULL,
    is_approved             BOOLEAN NOT NULL,
    buyer_name              TEXT NOT NULL,
    warehouse_city          TEXT NOT NULL
);

WITH dedup_po AS (
    SELECT
        *,
        ROW_NUMBER() OVER (PARTITION BY BTRIM(po_id) ORDER BY ctid) AS rn
    FROM bronze.raw_purchase_orders
)
INSERT INTO silver.fact_purchase_orders
SELECT
    BTRIM(po_id),
    silver.parse_mixed_date(po_date),
    silver.parse_mixed_date(promised_delivery_date),
    BTRIM(vendor_id),
    BTRIM(cost_center_id),
    BTRIM(material_id),
    ordered_qty,
    po_unit_price_sar,
    ROUND(ordered_qty * po_unit_price_sar, 2),
    BTRIM(po_status),
    (BTRIM(po_status) = 'Approved'),
    BTRIM(buyer_name),
    silver.clean_city(warehouse_city)
FROM dedup_po
WHERE rn = 1;

-- 6. Goods Receipts
CREATE TABLE silver.fact_goods_receipts (
    grn_id         TEXT PRIMARY KEY,
    po_id          TEXT NOT NULL REFERENCES silver.fact_purchase_orders(po_id),
    receipt_date   DATE NOT NULL,
    received_qty   INTEGER NOT NULL,
    damaged_qty    INTEGER NOT NULL,
    accepted_qty   INTEGER NOT NULL,
    warehouse_city TEXT NOT NULL
);

INSERT INTO silver.fact_goods_receipts
SELECT
    BTRIM(grn_id),
    BTRIM(po_id),
    silver.parse_mixed_date(receipt_date),
    received_qty,
    damaged_qty,
    GREATEST(0, received_qty - damaged_qty),
    silver.clean_city(warehouse_city)
FROM bronze.raw_goods_receipts;

-- 7. Vendor Invoices (Retains duplicate billing attempts flagged via Window Function for audit tracking)
CREATE TABLE silver.fact_vendor_invoices (
    invoice_id             TEXT PRIMARY KEY,
    vendor_invoice_ref     TEXT NOT NULL,
    po_id                  TEXT NOT NULL REFERENCES silver.fact_purchase_orders(po_id),
    vendor_id              TEXT NOT NULL REFERENCES silver.dim_vendors(vendor_id),
    invoice_date           DATE NOT NULL,
    due_date               DATE NOT NULL,
    billed_qty             INTEGER NOT NULL,
    invoice_unit_price_sar NUMERIC(12,2) NOT NULL,
    invoice_net_sar        NUMERIC(14,2) NOT NULL,
    vat_sar                NUMERIC(14,2) NOT NULL,
    invoice_gross_sar      NUMERIC(14,2) NOT NULL,
    duplicate_seq          INTEGER NOT NULL,
    is_duplicate_attempt   BOOLEAN NOT NULL
);

WITH ranked_invoices AS (
    SELECT
        BTRIM(invoice_id) AS invoice_id,
        BTRIM(vendor_invoice_ref) AS vendor_invoice_ref,
        BTRIM(po_id) AS po_id,
        BTRIM(vendor_id) AS vendor_id,
        silver.parse_mixed_date(invoice_date) AS invoice_date,
        silver.parse_mixed_date(due_date) AS due_date,
        billed_qty,
        invoice_unit_price_sar,
        invoice_net_sar,
        vat_sar,
        ROUND(invoice_net_sar + vat_sar, 2) AS invoice_gross_sar,
        ROW_NUMBER() OVER (
            PARTITION BY BTRIM(po_id), BTRIM(vendor_invoice_ref)
            ORDER BY silver.parse_mixed_date(invoice_date), BTRIM(invoice_id)
        ) AS duplicate_seq
    FROM bronze.raw_vendor_invoices
)
INSERT INTO silver.fact_vendor_invoices
SELECT
    invoice_id,
    vendor_invoice_ref,
    po_id,
    vendor_id,
    invoice_date,
    due_date,
    billed_qty,
    invoice_unit_price_sar,
    invoice_net_sar,
    vat_sar,
    invoice_gross_sar,
    duplicate_seq,
    (duplicate_seq > 1)
FROM ranked_invoices;

-- 8. Vendor Payments
CREATE TABLE silver.fact_payments (
    payment_id         TEXT PRIMARY KEY,
    invoice_id         TEXT NOT NULL REFERENCES silver.fact_vendor_invoices(invoice_id),
    payment_date       DATE NOT NULL,
    paid_amount_sar    NUMERIC(14,2) NOT NULL,
    discount_taken_sar NUMERIC(14,2) NOT NULL,
    payment_method     TEXT NOT NULL
);

INSERT INTO silver.fact_payments
SELECT
    BTRIM(payment_id),
    BTRIM(invoice_id),
    silver.parse_mixed_date(payment_date),
    paid_amount_sar,
    discount_taken_sar,
    BTRIM(payment_method)
FROM bronze.raw_payments;
