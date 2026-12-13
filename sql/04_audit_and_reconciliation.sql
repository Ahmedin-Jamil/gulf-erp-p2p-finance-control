-- Phase 2 & 3 Verification: Automated Data Quality Checks & Financial Reconciliation

-- PART A: 8 Automated Integrity & Medallion Cleaning Assertions (Expect issue_count = 0, PASS)
SELECT
    '1. PO deduplication exactness (no duplicate po_id in silver)' AS check_name,
    COUNT(*) AS issue_count,
    CASE WHEN COUNT(*) = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM (
    SELECT po_id FROM silver.fact_purchase_orders GROUP BY po_id HAVING COUNT(*) > 1
) d

UNION ALL

SELECT
    '2. Zero NULL dates after mixed-format parsing' AS check_name,
    (
        (SELECT COUNT(*) FROM silver.fact_purchase_orders WHERE po_date IS NULL OR promised_delivery_date IS NULL)
        + (SELECT COUNT(*) FROM silver.fact_goods_receipts WHERE receipt_date IS NULL)
        + (SELECT COUNT(*) FROM silver.fact_vendor_invoices WHERE invoice_date IS NULL OR due_date IS NULL)
        + (SELECT COUNT(*) FROM silver.fact_payments WHERE payment_date IS NULL)
    ) AS issue_count,
    CASE WHEN (
        (SELECT COUNT(*) FROM silver.fact_purchase_orders WHERE po_date IS NULL OR promised_delivery_date IS NULL)
        + (SELECT COUNT(*) FROM silver.fact_goods_receipts WHERE receipt_date IS NULL)
        + (SELECT COUNT(*) FROM silver.fact_vendor_invoices WHERE invoice_date IS NULL OR due_date IS NULL)
        + (SELECT COUNT(*) FROM silver.fact_payments WHERE payment_date IS NULL)
    ) = 0 THEN 'PASS' ELSE 'FAIL' END AS status

UNION ALL

SELECT
    '3. Standardized cities only (Dammam/Jubail/Riyadh/Jeddah/Dubai/Shanghai/Hamburg/Pune)' AS check_name,
    COUNT(*) AS issue_count,
    CASE WHEN COUNT(*) = 0 THEN 'PASS' ELSE 'FAIL' END AS status
FROM (
    SELECT city FROM silver.dim_vendors
    WHERE city NOT IN ('Dammam', 'Jubail', 'Riyadh', 'Jeddah', 'Dubai', 'Shanghai', 'Hamburg', 'Pune')
    UNION ALL
    SELECT warehouse_city FROM silver.fact_purchase_orders
    WHERE warehouse_city NOT IN ('Dammam', 'Jubail', 'Riyadh', 'Jeddah')
) c

UNION ALL

SELECT
    '4. Invoice net matches Gold 3-Way Match 1:1 (exact row & SAR reconciliation)' AS check_name,
    (
        SELECT COUNT(*) FROM (
            SELECT COUNT(*), SUM(invoice_net_sar) FROM silver.fact_vendor_invoices
            EXCEPT
            SELECT COUNT(*), SUM(invoice_net_sar) FROM gold.mart_three_way_match
        ) diff
    ) AS issue_count,
    CASE WHEN (
        SELECT COUNT(*) FROM (
            SELECT COUNT(*), SUM(invoice_net_sar) FROM silver.fact_vendor_invoices
            EXCEPT
            SELECT COUNT(*), SUM(invoice_net_sar) FROM gold.mart_three_way_match
        ) diff
    ) = 0 THEN 'PASS' ELSE 'FAIL' END AS status

UNION ALL

SELECT
    '5. Open payable count & SAR reconcile between 3-Way Match and AP Aging' AS check_name,
    (
        SELECT COUNT(*) FROM (
            SELECT COUNT(*), SUM(invoice_gross_sar) FROM gold.mart_three_way_match WHERE payment_status = 'Open Payable'
            EXCEPT
            SELECT COUNT(*), SUM(open_payable_sar) FROM gold.mart_ap_aging
        ) diff
    ) AS issue_count,
    CASE WHEN (
        SELECT COUNT(*) FROM (
            SELECT COUNT(*), SUM(invoice_gross_sar) FROM gold.mart_three_way_match WHERE payment_status = 'Open Payable'
            EXCEPT
            SELECT COUNT(*), SUM(open_payable_sar) FROM gold.mart_ap_aging
        ) diff
    ) = 0 THEN 'PASS' ELSE 'FAIL' END AS status

UNION ALL

SELECT
    '6. Budget totals reconcile 1:1 between Silver and Gold' AS check_name,
    (
        SELECT COUNT(*) FROM (
            SELECT COUNT(*), SUM(budget_sar) FROM silver.fact_budgets
            EXCEPT
            SELECT COUNT(*), SUM(budget_sar) FROM gold.mart_budget_variance
        ) diff
    ) AS issue_count,
    CASE WHEN (
        SELECT COUNT(*) FROM (
            SELECT COUNT(*), SUM(budget_sar) FROM silver.fact_budgets
            EXCEPT
            SELECT COUNT(*), SUM(budget_sar) FROM gold.mart_budget_variance
        ) diff
    ) = 0 THEN 'PASS' ELSE 'FAIL' END AS status

UNION ALL

SELECT
    '7. Valid invoiced spend reconciles 1:1 between 3-Way Match and Budget Variance' AS check_name,
    (
        SELECT COUNT(*) FROM (
            SELECT SUM(invoice_net_sar) FROM gold.mart_three_way_match WHERE NOT is_duplicate_attempt
            EXCEPT
            SELECT SUM(actual_invoiced_net_sar) FROM gold.mart_budget_variance
        ) diff
    ) AS issue_count,
    CASE WHEN (
        SELECT COUNT(*) FROM (
            SELECT SUM(invoice_net_sar) FROM gold.mart_three_way_match WHERE NOT is_duplicate_attempt
            EXCEPT
            SELECT SUM(actual_invoiced_net_sar) FROM gold.mart_budget_variance
        ) diff
    ) = 0 THEN 'PASS' ELSE 'FAIL' END AS status;

-- PART B: 3-Way Match Audit Breakdown (Counts & SAR Exposure)
SELECT
    match_status,
    COUNT(*) AS invoice_count,
    ROUND(COUNT(*) * 100.0 / SUM(COUNT(*)) OVER (), 2) AS pct_of_invoices,
    TO_CHAR(SUM(invoice_net_sar), 'FM999,999,990.00') AS invoiced_net_sar,
    TO_CHAR(SUM(blocked_risk_sar), 'FM999,999,990.00') AS blocked_risk_sar
FROM gold.mart_three_way_match
GROUP BY match_status
ORDER BY SUM(blocked_risk_sar) DESC, invoice_count DESC;

-- PART C: AP Aging Working Capital Summary (As-Of 2026-12-09)
SELECT
    aging_bucket,
    COUNT(*) AS open_invoices,
    TO_CHAR(SUM(open_payable_sar), 'FM999,999,990.00') AS open_payable_sar,
    TO_CHAR(SUM(blocked_risk_sar), 'FM999,999,990.00') AS disputed_at_risk_sar
FROM gold.mart_ap_aging
GROUP BY aging_bucket, aging_sort_order
ORDER BY aging_sort_order;

-- PART D: Top 5 Vendors by Financial Exception Exposure
SELECT
    v.vendor_name,
    v.vendor_tier,
    COUNT(*) AS total_invoices,
    SUM(CASE WHEN m.match_status != 'Clean 3-Way Match' THEN 1 ELSE 0 END) AS exception_invoices,
    ROUND(
        SUM(CASE WHEN m.match_status != 'Clean 3-Way Match' THEN 1 ELSE 0 END) * 100.0 / COUNT(*),
        2
    ) AS exception_rate_pct,
    TO_CHAR(SUM(m.blocked_risk_sar), 'FM999,999,990.00') AS total_blocked_risk_sar
FROM gold.mart_three_way_match m
INNER JOIN gold.dim_vendors v ON m.vendor_id = v.vendor_id
GROUP BY v.vendor_name, v.vendor_tier
ORDER BY SUM(m.blocked_risk_sar) DESC
LIMIT 5;

-- PART E: Cost Center Budget vs. Actual Spend Summary (FY 2025-2026)
SELECT
    cc.cost_center_name,
    TO_CHAR(SUM(b.budget_sar), 'FM999,999,990.00') AS total_budget_sar,
    TO_CHAR(SUM(b.actual_invoiced_net_sar), 'FM999,999,990.00') AS actual_invoiced_net_sar,
    TO_CHAR(SUM(b.budget_remaining_sar), 'FM999,999,990.00') AS variance_sar,
    ROUND(
        (SUM(b.actual_invoiced_net_sar) - SUM(b.budget_sar)) * 100.0 / SUM(b.budget_sar),
        2
    ) AS variance_pct
FROM gold.mart_budget_variance b
INNER JOIN gold.dim_cost_centers cc ON b.cost_center_id = cc.cost_center_id
GROUP BY cc.cost_center_name
ORDER BY SUM(b.actual_invoiced_net_sar) DESC;
