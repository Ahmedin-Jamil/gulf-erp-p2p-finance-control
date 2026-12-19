# Live Odoo 17 Community ERP Integration (`XML-RPC` → PostgreSQL Medallion DW)

This module extends the **Gulf Industrial Supply Co.** Procure-to-Pay (P2P) & Finance Control System with a **live, containerized Odoo 17 Community ERP instance** (`Purchase`, `Inventory`, `Invoicing/Accounting`, `Analytic Accounting`, and Saudi `l10n_sa` 15% VAT localization).

Instead of relying only on static CSV extracts, `extract_odoo_to_dw.py` connects directly to Odoo's **`XML-RPC` External API** (`http://localhost:8069/xmlrpc/2/object`), extracts live transactional ERP records into an isolated PostgreSQL analytical database (`gulf_erp_odoo_dw`), and runs the exact same **`Bronze -> Silver -> Gold`** Medallion transformations and **`7 / 7` Automated SQL Reconciliation Checks** (`sql/01_bronze_schema.sql` through `sql/04_audit_and_reconciliation.sql`).

> **Zero Collision Guarantee:** The live Odoo analytical pipeline runs on an isolated PostgreSQL container port (`127.0.0.1:5440`, database `gulf_erp_odoo_dw`), keeping the primary 5,539-row benchmark database (`gulf_erp_dw` on `5432`) and public Power BI Control Tower 100% untouched.

---

## 1. Enterprise ERP Controls Configured in Odoo 17

`seed_odoo_p2p.py` programmatically configures a production-style Saudi B2B industrial procurement environment:

- **Company & Localization:** `Gulf Industrial Supply Co.` (`Dammam, Saudi Arabia`, base currency `SAR`, ZATCA `15%` Purchase VAT via `l10n_sa`).
- **Segregation of Duties (SoD) & Two-Step PO Approval (`> 25,000 SAR`):**
  - `admin` / `admin` — **Systems & Purchase Manager** (`purchase.group_purchase_manager`).
  - `buyer` / `buyer` — **Junior Procurement Buyer** (`purchase.group_purchase_user`). Any Purchase Order over **25,000 SAR** confirmed by `buyer` is automatically halted by Odoo in the **`To Approve`** (`to approve`) state until a Purchase Manager approves it.
- **3-Way Match Bill Control (`purchase_method = 'receive'`):** All 8 storable industrial products (`detailed_type = 'product'`) enforce **Bill Control: On received quantities**, linking Purchase Orders (`purchase.order`), Warehouse Goods Receipts (`stock.picking`), and Vendor Bills (`account.move`).
- **4 Regional Saudi Warehouses:** `Dammam Industrial Hub (DMM)`, `Jubail Petrochem Depot (JBL)`, `Riyadh Central Logistics (RUH)`, and `Jeddah Red Sea Port (JED)`.
- **6 Departmental Analytic Cost Centers:** `CC-100` (`Plant Operations`), `CC-200` (`Maintenance & MRO`), `CC-300` (`Warehouse & Logistics`), `CC-400` (`HSE & Safety`), `CC-500` (`IT & Automation`), and `CC-600` (`Facilities & Fleet`).

---

## 2. Quick Start (100% Local & Free Forever)

```powershell
# 1. Start Odoo 17 Community + PostgreSQL 15 containers
cd odoo_integration
docker compose up -d
cd ..

# 2. Initialize Gulf Industrial Supply Co., master data & 7 live P2P audit scenarios
python odoo_integration/seed_odoo_p2p.py

# 3. Extract live Odoo ERP records via XML-RPC -> Bronze -> Silver -> Gold & run 7 SQL checks
python odoo_integration/extract_odoo_to_dw.py
```

Full live audit results are written to [`../logs/odoo_live_audit_report.txt`](../logs/odoo_live_audit_report.txt).

---

## 3. Seeded Live P2P Audit Scenarios inside Odoo (`http://localhost:8069`)

| PO Ref | Vendor (`Tier`) | Scenario Tested in Odoo 17 | Odoo Operational State | Gold 3-Way Match Result |
| :--- | :--- | :--- | :--- | :--- |
| `P00001` | Al-Majd Industrial Piping (`Strategic`) | Ordered `10`, received `10` (`DMM`), billed `10 × 1,450 SAR`, paid via Bank (`BNK1`) | `Purchase Order` · GRN `Done` · Bill `Paid` | **Clean 3-Way Match** (`0.00 SAR` risk) |
| `P00002` | Riyadh Power & Controls (`Strategic`) | Ordered `6`, received `6` (`RUH`), billed `6 × 2,650 SAR`, open within Net 30 terms | `Purchase Order` · GRN `Done` · Bill `Posted` | **Clean 3-Way Match** (`Open Payable`) |
| `P00003` | Desert Horizon Heavy Parts (`Probation`) | Contract PO at `3,200 SAR`, received `8`, vendor billed at **`3,650 SAR`** (`+450/unit`) | `Purchase Order` · GRN `Done` · Bill `Posted` | **Price Overcharge** (`3,600.00 SAR` blocked) |
| `P00004` | Sinochem Industrial Imports (`Probation`) | Ordered `20` valves, Jubail warehouse validated only **`14`**, vendor billed all **`20`** | `Purchase Order` · Partial GRN `Done` · Bill `Posted` | **Quantity Variance** (`11,880.00 SAR` blocked) |
| `P00005` | Eastern Province Hydraulics (`Approved`) | Ordered `25` pipes, receipt still waiting (`Ready`, **not received**), vendor billed early | `Purchase Order` · GRN `Assigned` · Bill `Posted` | **Missing Goods Receipt** (`10,500.00 SAR` blocked) |
| `P00006` | Arabian Gulf Valves (`Strategic`) | Legitimate bill `INV-AGV-2026-655` paid, then **second bill** posted with same ref & PO | `Purchase Order` · GRN `Done` · `2` Bills | **Duplicate Invoice** (`13,350.00 SAR` blocked) |
| `P00007` | Jeddah Safety & PPE (`Approved`) | `32,000 SAR` order confirmed by Junior Buyer (`> 25k SAR` limit), **held in `To Approve`**, vendor billed | **`To Approve`** (`to approve`) · Bill `Posted` | **Unapproved PO** (`32,000.00 SAR` blocked) |

---

## 4. Hands-On ERP Walkthrough (Test Your Own Transactions in Odoo)

1. Open **`http://localhost:8069`** in your browser and sign in:
   - **Purchase Manager / Admin:** `admin` / `admin`
   - **Junior Buyer (to test >25,000 SAR approval hold):** `buyer` / `buyer`
2. **Create a Purchase Order:** Go to **Purchase → New**, choose a vendor (e.g., *Al-Majd Industrial Piping Co.*), add a product (e.g., `[MAT-101] Carbon Steel Gate Valve 4-Inch`), assign an **Analytic** cost center (`CC-100`..`CC-600`), and click **Confirm Order**.
3. **Receive Goods in Warehouse:** Click the **Receipt (`1`)** smart button at the top right of the PO (or open **Inventory → Receipts**), enter the actual `Quantity` received, and click **Validate**.
4. **Post Vendor Bill:** Return to the PO and click **Create Bill**, enter a `Bill Reference` and `Bill Date` (within `2025-01-01`–`2026-12-31`), optionally change the billed price or quantity to test a 3-Way Match exception, and click **Confirm**.
5. **Re-run the Data Warehouse Pipeline:**
   ```powershell
   python odoo_integration/extract_odoo_to_dw.py
   ```
   Your newly created Odoo transaction will immediately flow through `Bronze -> Silver -> Gold` and appear in the 3-Way Match audit summary!
