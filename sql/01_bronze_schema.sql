-- Phase 1: Bronze Layer Schema (Raw As-Is Ingestion into PostgreSQL)
-- All dates/text stay VARCHAR/TEXT in bronze so messy source formats load without failing;
-- normalization, parsing, and deduplication happen strictly in silver.*

CREATE SCHEMA IF NOT EXISTS bronze;

DROP TABLE IF EXISTS bronze.raw_payments;
DROP TABLE IF EXISTS bronze.raw_vendor_invoices;
DROP TABLE IF EXISTS bronze.raw_goods_receipts;
DROP TABLE IF EXISTS bronze.raw_purchase_orders;
DROP TABLE IF EXISTS bronze.raw_budgets;
DROP TABLE IF EXISTS bronze.raw_materials;
DROP TABLE IF EXISTS bronze.raw_cost_centers;
DROP TABLE IF EXISTS bronze.raw_vendors;

CREATE TABLE bronze.raw_vendors (
    vendor_id          TEXT,
    vendor_name        TEXT,
    city               TEXT,
    country            TEXT,
    payment_terms_days INTEGER,
    early_discount_pct NUMERIC(6,4),
    vendor_tier        TEXT,
    tax_id             TEXT
);

CREATE TABLE bronze.raw_cost_centers (
    cost_center_id               TEXT,
    cost_center_name             TEXT,
    annual_budget_baseline_sar   NUMERIC(14,2)
);

CREATE TABLE bronze.raw_materials (
    material_id            TEXT,
    material_name          TEXT,
    material_group         TEXT,
    uom                    TEXT,
    standard_unit_cost_sar NUMERIC(12,2),
    preferred_vendor_id    TEXT
);

CREATE TABLE bronze.raw_budgets (
    budget_id      TEXT,
    fiscal_month   TEXT,
    cost_center_id TEXT,
    budget_sar     NUMERIC(14,2)
);

CREATE TABLE bronze.raw_purchase_orders (
    po_id                   TEXT,
    po_date                 TEXT,
    promised_delivery_date  TEXT,
    vendor_id               TEXT,
    cost_center_id          TEXT,
    material_id             TEXT,
    ordered_qty             INTEGER,
    po_unit_price_sar       NUMERIC(12,2),
    po_status               TEXT,
    buyer_name              TEXT,
    warehouse_city          TEXT
);

CREATE TABLE bronze.raw_goods_receipts (
    grn_id         TEXT,
    po_id          TEXT,
    receipt_date   TEXT,
    received_qty   INTEGER,
    damaged_qty    INTEGER,
    warehouse_city TEXT
);

CREATE TABLE bronze.raw_vendor_invoices (
    invoice_id             TEXT,
    vendor_invoice_ref     TEXT,
    po_id                  TEXT,
    vendor_id              TEXT,
    invoice_date           TEXT,
    due_date               TEXT,
    billed_qty             INTEGER,
    invoice_unit_price_sar NUMERIC(12,2),
    invoice_net_sar        NUMERIC(14,2),
    vat_sar                NUMERIC(14,2)
);

CREATE TABLE bronze.raw_payments (
    payment_id         TEXT,
    invoice_id         TEXT,
    payment_date       TEXT,
    paid_amount_sar    NUMERIC(14,2),
    discount_taken_sar NUMERIC(14,2),
    payment_method     TEXT
);
