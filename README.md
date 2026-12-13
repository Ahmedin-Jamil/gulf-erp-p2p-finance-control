# Gulf Industrial Supply Co. — Enterprise ERP Procure-to-Pay (P2P) & Finance Control System

**[Live Interactive Power BI Dashboard (No Login Required)](https://app.powerbi.com/view?r=eyJrIjoiZTVlNGM5NGItMWEwNS00OTIyLWE5YzAtODE4MjRiZGJiMjJiIiwidCI6ImE1MTVlN2M0LThjZjctNGY5Ny1iMjNiLTk2NDkxNjQ1ZjdmMCIsImMiOjEwfQ%3D%3D&pageName=d4a6a347acce1b28d049)**

End-to-end **PostgreSQL Medallion Data Warehouse (`Bronze -> Silver -> Gold`)** and **Power BI Control Tower (`.pbip` TMDL + `.pbix`)** auditing **5,539** raw Saudi B2B Procure-to-Pay records (`FY 2025-01` through `FY 2026-11`, as-of `2026-12-09`) across Purchase Orders, Goods Receipts, Vendor Invoices, Payments, and Cost Center Budgets.

---

## Executive Summary & Audited Financial Findings

Across **32.83M SAR** in valid invoiced spend (**1,407** submitted invoices), overall company spend sits close to total budget (**+0.42%** variance vs. **32.69M SAR** budget), but automated SQL and Power BI audit controls surfaced three high-impact operational leaks:

1. **3.62M SAR Blocked in 3-Way Match Exceptions (`254 / 1,407` invoices — `18.05%` exception rate):**
   - **Unapproved POs (`58` invoices — `1,695,340.59 SAR`)** represent the #1 control breach, followed by **Duplicate Vendor Invoices (`27` — `552,302.66 SAR`)**, **Missing Goods Receipts (`17` — `502,076.84 SAR`)**, **Quantity Variances (`48` — `450,459.24 SAR`)**, **Price Overcharges (`97` — `318,505.40 SAR`)**, and **Combined Price & Qty Variances (`7` — `99,295.60 SAR`)**.
2. **Probation Vendors Drive Disproportionate Risk:**
   - All three `Probation`-tier vendors sit cleanly at the top-right of the risk matrix: **Sinochem Industrial Imports** (`45.05%` exception rate | `696,536.67 SAR` blocked), **Desert Horizon Heavy Parts** (`45.00%` | `537,935.95 SAR`), and **Deccan Valve Works Pvt.** (`39.02%` | `417,983.68 SAR`).
3. **Working Capital Bottleneck & Departmental Overruns:**
   - **Maintenance & MRO (`+14.95%`, `-1,029,057.12 SAR`)** and **HSE & Safety (`+12.70%`, `-394,971.94 SAR`)** breached budgets due to urgent spot ordering, while **IT & Automation (`-8.12%`)**, **Plant Operations (`-7.32%`)**, and **Warehouse & Logistics (`-4.88%`)** stayed under budget.
   - Out of **6,881,465.44 SAR** in Open Payables (`226` invoices), **3.90M SAR** is >30 days overdue and **1.90M SAR** is disputed on audit hold — including **1.56M SAR** stalled in the **61–90+ Days** aging bucket specifically due to unresolved 3-Way Match failures.

---

## Dashboard Control Tower Preview

### Page 1: Procurement & Budget Control
![Procurement and Budget Control](images/01_procurement_budget_control.png)

### Page 2: 3-Way Match Audit & Vendor Risk Control Tower
![3-Way Match and Vendor Audit](images/02_three_way_match_vendor_audit.png)

### Page 3: Working Capital & Accounts Payable Aging
![Working Capital and AP Aging](images/03_working_capital_ap_aging.png)

---

## Medallion Warehouse Architecture

```mermaid
flowchart LR
    A[Raw ERP Extracts<br/>8 CSVs · 5,539 rows<br/>Dirty dates, cities, dups] --> B[(PostgreSQL bronze.*<br/>As-is staging tables)]
    B --> C[(PostgreSQL silver.*<br/>Date/City cleaning, FKs,<br/>ROW_NUMBER dedup & dup flags)]
    C --> D[(PostgreSQL gold.*<br/>4 Conformed Dimensions +<br/>3 Enterprise P2P Marts)]
    D --> E[Automated SQL Audit<br/>7 / 7 PASS Checks<br/>0.00 SAR Variance]
    D --> F[Power BI Control Tower<br/>.pbip TMDL + .pbix<br/>Role-Playing Dates + 16 DAX KPIs]
    E -. 1:1 Penny Match .-> F
```

---

## Kimball Bus Matrix & Role-Playing Date Model

![Star Schema Data Model](images/04_star_schema_model.png)

* **4 Conformed Dimensions (`gold.dim_*`):** `Dim_Date` (`2025-01-01` to `2026-12-31`), `Dim_Vendors`, `Dim_Cost_Centers`, `Dim_Materials`.
* **3 Enterprise Fact Marts (`gold.mart_*`):** `Fact_Three_Way_Match`, `Fact_AP_Aging`, `Fact_Budget_Variance` — connected **only** through shared single-direction `1 -> *` relationships (zero Fact-to-Fact or bi-directional links).
* **Role-Playing Dates (`USERELATIONSHIP`):** `Dim_Date[date_key]` maintains active relationships to `invoice_date` and `budget_month_date`, plus inactive dashed relationships to `po_date` and `due_date` activated dynamically via `USERELATIONSHIP` in `[PO Spend by Order Date SAR]`.
* **Git-Tracked Semantic Model (`pbip/`):** Exported as a **Power BI Project (`.pbip`)** with human-readable **TMDL** table, relationship, and DAX measure definitions alongside `gulf_erp_control_tower.pbix`.

---

## Cross-Layer Reconciliation & Automated SQL Data Quality (`7 / 7 PASS`)

Full execution output is captured in [`logs/medallion_audit_report.txt`](logs/medallion_audit_report.txt). Every KPI reconciles 1:1 between PostgreSQL (`gold.*`) and Power BI DAX:

| Metric | PostgreSQL (`gold.*`) | Power BI DAX | Status |
|---|---:|---:|---|
| Total Submitted Invoices | 1,407 | 1,407 | Exact Match |
| 3-Way Match Exceptions (`Rate %`) | 254 (`18.05%`) | 254 (`18.05%`) | Exact Match |
| Blocked Audit Risk Exposure (`SAR`) | 3,617,980.33 | 3,617,980.33 | Exact Match |
| Total Department Budget (`SAR`) | 32,690,174.32 | 32,690,174.32 | Exact Match |
| Valid Invoiced Spend (`SAR`) | 32,828,243.08 | 32,828,243.08 | Exact Match |
| Net Budget Variance (`SAR` / `%`) | -138,068.76 (`+0.42%`) | -138,068.76 (`+0.42%`) | Exact Match |
| Open Payables (`226` Invoices, `SAR`) | 6,881,465.44 | 6,881,465.44 | Exact Match |
| Disputed Open AP on Hold (`SAR`) | 1,904,087.09 | 1.90M | Exact Match |

### Automated SQL Integrity Suite (`sql/04_audit_and_reconciliation.sql`)
1. PO deduplication exactness (`1,425` raw -> `1,400` unique `po_id` in `silver`, `0` duplicates) — **PASS**
2. Zero `NULL` dates after parsing mixed `YYYY-MM-DD`, `DD/MM/YYYY`, and `YYYY/MM/DD` formats — **PASS**
3. Standardized city spellings across Saudi/GCC/international vendors & warehouses — **PASS**
4. 1:1 row and SAR reconciliation between `silver.fact_vendor_invoices` and `gold.mart_three_way_match` — **PASS**
5. 1:1 open payable count and SAR reconciliation between `gold.mart_three_way_match` and `gold.mart_ap_aging` — **PASS**
6. 1:1 budget reconciliation between `silver.fact_budgets` and `gold.mart_budget_variance` — **PASS**
7. 1:1 valid invoiced spend reconciliation between `gold.mart_three_way_match` and `gold.mart_budget_variance` — **PASS**

---

## Reproducibility Quick Start

```powershell
# 1. Regenerate deterministic dirty ERP dataset (5,539 rows)
python scripts/generate_dirty_erp_data.py

# 2. Build Bronze -> Silver -> Gold layers in PostgreSQL & run all 7 audit checks
python scripts/run_medallion_pipeline.py --port 5432 --reload-bronze

# 3. Open Power BI Project (TMDL) or binary workbook
# pbip/gulf_erp_control_tower.pbip  |  gulf_erp_control_tower.pbix
```

---

## Repository Structure

```text
gulf-erp-p2p-finance-control/
├── README.md
├── gulf_erp_control_tower.pbix            # Portable Power BI Desktop workbook
├── pbip/                                  # Git-friendly Power BI Project (TMDL semantic model + report JSON)
│   ├── gulf_erp_control_tower.pbip
│   ├── gulf_erp_control_tower.Report/
│   └── gulf_erp_control_tower.SemanticModel/
├── sql/
│   ├── 01_bronze_schema.sql               # Raw staging DDL
│   ├── 02_silver_cleaning.sql             # Parsing functions, normalization, dedup & duplicate invoice flags
│   ├── 03_gold_p2p_marts.sql              # Kimball dimensions + 3-Way Match, AP Aging & Budget marts
│   └── 04_audit_and_reconciliation.sql    # 7 automated PASS/FAIL checks + executive reconciliation queries
├── scripts/
│   ├── generate_dirty_erp_data.py         # Deterministic B2B ERP data generator with controlled anomalies
│   ├── load_to_postgres.py                # PostgreSQL COPY bronze loader
│   └── run_medallion_pipeline.py          # End-to-end Bronze -> Silver -> Gold runner + report exporter
├── data/raw/                              # 8 dirty ERP CSV source tables (5,539 rows)
├── logs/medallion_audit_report.txt        # Verified PostgreSQL audit output
└── images/                                # 4 cropped dashboard & Star Schema screenshots
```
