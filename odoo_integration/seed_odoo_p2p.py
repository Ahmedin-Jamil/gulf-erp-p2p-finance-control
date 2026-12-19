"""Initialize and seed Odoo 17 Community ERP (`http://localhost:8069`) via XML-RPC.

Configures:
- Company: Gulf Industrial Supply Co. (Dammam, Saudi Arabia, SAR currency, ZATCA 15% VAT)
- Segregation of Duties (SoD): Two-step Purchase Order Manager Approval > 25,000 SAR
  with separate Junior Buyer (`buyer` / `buyer`) and Systems/Purchase Admin (`admin` / `admin`)
- 4 Regional Saudi Warehouses (Dammam DMM, Jubail JBL, Riyadh RUH, Jeddah JED)
- 6 Departmental Analytic Cost Centers (CC-100 .. CC-600)
- 8 Gulf & International Industrial Vendors (Strategic / Approved / Probation tiers)
- 8 Storable Industrial Products configured with 3-Way Match Bill Control (`purchase_method = 'receive'`)
- 7 End-to-End Live P2P Scenarios (8 Vendor Bills) covering Clean 3-Way Match (Paid & Open),
  Price Overcharge, Short-Delivery Quantity Variance, Missing Goods Receipt, Duplicate Vendor Bill,
  and Unapproved PO (>25,000 SAR held in `To Approve`).
"""

from __future__ import annotations

import os
import time
import xmlrpc.client
from typing import Any

ODOO_URL = os.getenv("ODOO_URL", "http://localhost:8069")
MASTER_PW = os.getenv("ODOO_MASTER_PW", "gulf_erp_master_2026")
ODOO_DB = os.getenv("ODOO_DB", "gulf_industrial_odoo")
ADMIN_LOGIN = os.getenv("ODOO_USER", "admin")
ADMIN_PW = os.getenv("ODOO_PASSWORD", "admin")
BUYER_LOGIN = "buyer"
BUYER_PW = "buyer"


class OdooRPC:
    """Thin XML-RPC wrapper for Odoo 17 external API."""

    def __init__(self, url: str, db: str, login: str, password: str) -> None:
        self.url = url
        self.db = db
        self.login = login
        self.password = password
        self.common = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/common", allow_none=True)
        self.models = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/object", allow_none=True)
        uid = self.common.authenticate(db, login, password, {})
        if not uid:
            raise RuntimeError(f"Authentication failed for {login} on {db}")
        self.uid = uid

    def call(self, model: str, method: str, args: list[Any], kwargs: dict[str, Any] | None = None) -> Any:
        return self.models.execute_kw(self.db, self.uid, self.password, model, method, args, kwargs or {})


def ensure_database_and_modules() -> None:
    common = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/common", allow_none=True)
    db_srv = xmlrpc.client.ServerProxy(f"{ODOO_URL}/xmlrpc/2/db", allow_none=True)

    for _ in range(20):
        try:
            ver = common.version()
            print(f"Connected to Odoo {ver.get('server_version')} at {ODOO_URL}")
            break
        except Exception:
            time.sleep(2)
    else:
        raise RuntimeError(f"Odoo server did not respond at {ODOO_URL}")

    if ODOO_DB not in db_srv.list():
        print(f"Creating Odoo database '{ODOO_DB}' (Country: Saudi Arabia, Demo: False)...")
        db_srv.create_database(MASTER_PW, ODOO_DB, False, "en_US", ADMIN_PW, ADMIN_LOGIN, "sa")

    rpc = OdooRPC(ODOO_URL, ODOO_DB, ADMIN_LOGIN, ADMIN_PW)
    target_mods = ["account", "stock", "purchase", "analytic", "l10n_sa"]
    mods = rpc.call(
        "ir.module.module",
        "search_read",
        [[["name", "in", target_mods]]],
        {"fields": ["id", "name", "state"]},
    )
    to_install = [m["id"] for m in mods if m["state"] != "installed"]
    if to_install:
        print("Installing ERP modules:", [m["name"] for m in mods if m["state"] != "installed"])
        rpc.call("ir.module.module", "button_immediate_install", [to_install])


def configure_company_and_settings(rpc: OdooRPC) -> int:
    sa_ids = rpc.call("res.country", "search", [[["code", "=", "SA"]]])
    sa_id = sa_ids[0]

    rpc.call(
        "res.company",
        "write",
        [[1], {
            "name": "Gulf Industrial Supply Co.",
            "city": "Dammam",
            "country_id": sa_id,
            "vat": "300998877600003",
            "street": "King Fahd Industrial Port Road",
        }],
    )
    rpc.call("res.users", "write", [[rpc.uid], {"name": "Jamil Ahmedin (Systems & Procurement Admin)"}])

    # Enable Analytic Accounting + Two-Step PO Approval (> 25,000 SAR)
    cfg_id = rpc.call(
        "res.config.settings",
        "create",
        [{
            "group_analytic_accounting": True,
            "group_stock_multi_locations": True,
            "po_order_approval": True,
            "po_double_validation": "two_step",
            "po_double_validation_amount": 25000.0,
        }],
    )
    rpc.call("res.config.settings", "execute", [[cfg_id]])
    print("Configured Gulf Industrial Supply Co. + Analytic Cost Centers + 25,000 SAR PO Approval Gate.")

    # Create Junior Buyer user (has Purchase User rights, NOT Purchase Manager) to test real SoD holds
    xmlids = rpc.call(
        "ir.model.data",
        "search_read",
        [[
            ["module", "in", ["base", "purchase", "stock"]],
            ["name", "in", ["group_user", "group_purchase_user", "group_purchase_manager"]],
        ]],
        {"fields": ["module", "name", "res_id"]},
    )
    grp_map = {f"{x['module']}.{x['name']}": x["res_id"] for x in xmlids}

    buyer_ids = rpc.call("res.users", "search", [[["login", "=", BUYER_LOGIN]]])
    if not buyer_ids:
        buyer_id = rpc.call(
            "res.users",
            "create",
            [{
                "name": "Faisal Al-Harbi (Buyer)",
                "login": BUYER_LOGIN,
                "password": BUYER_PW,
                "company_id": 1,
                "company_ids": [[6, 0, [1]]],
                "groups_id": [
                    [4, grp_map["base.group_user"]],
                    [4, grp_map["purchase.group_purchase_user"]],
                    [3, grp_map["purchase.group_purchase_manager"]],
                ],
            }],
        )
    else:
        buyer_id = buyer_ids[0]
        rpc.call(
            "res.users",
            "write",
            [[buyer_id], {
                "groups_id": [
                    [4, grp_map["base.group_user"]],
                    [4, grp_map["purchase.group_purchase_user"]],
                    [3, grp_map["purchase.group_purchase_manager"]],
                ],
            }],
        )
    return buyer_id


def seed_warehouses(rpc: OdooRPC) -> dict[str, dict[str, Any]]:
    sa_id = rpc.call("res.country", "search", [[["code", "=", "SA"]]])[0]
    specs = [
        ("DMM", "Dammam Industrial Hub", "Dammam"),
        ("JBL", "Jubail Petrochem Depot", "Jubail"),
        ("RUH", "Riyadh Central Logistics", "Riyadh"),
        ("JED", "Jeddah Red Sea Port", "Jeddah"),
    ]
    warehouses: dict[str, dict[str, Any]] = {}

    # Rename default WH (id=1) to DMM if still 'WH'
    wh1 = rpc.call("stock.warehouse", "read", [[1]], {"fields": ["id", "code", "partner_id"]})
    if wh1 and wh1[0]["code"] == "WH":
        rpc.call("stock.warehouse", "write", [[1], {"name": "Dammam Industrial Hub", "code": "DMM"}])

    for code, name, city in specs:
        found = rpc.call(
            "stock.warehouse",
            "search_read",
            [[["code", "=", code]]],
            {"fields": ["id", "name", "code", "in_type_id", "partner_id"]},
        )
        if not found:
            partner_id = rpc.call(
                "res.partner",
                "create",
                [{"name": name, "city": city, "country_id": sa_id, "company_type": "company"}],
            )
            wh_id = rpc.call(
                "stock.warehouse",
                "create",
                [{"name": name, "code": code, "partner_id": partner_id}],
            )
            wh = rpc.call(
                "stock.warehouse",
                "read",
                [[wh_id]],
                {"fields": ["id", "name", "code", "in_type_id", "partner_id"]},
            )[0]
        else:
            wh = found[0]
            if wh.get("partner_id"):
                rpc.call("res.partner", "write", [[wh["partner_id"][0]], {"city": city, "country_id": sa_id}])
        warehouses[city] = wh

    print("Seeded 4 Regional Saudi Warehouses:", ", ".join(f"{c} ({w['code']})" for c, w in warehouses.items()))
    return warehouses


def seed_cost_centers(rpc: OdooRPC) -> dict[str, int]:
    plans = rpc.call("account.analytic.plan", "search_read", [[["name", "=", "Department Cost Centers"]]], {"fields": ["id"]})
    if plans:
        plan_id = plans[0]["id"]
    else:
        plan_id = rpc.call("account.analytic.plan", "create", [{"name": "Department Cost Centers"}])

    cc_specs = [
        ("CC-100", "Plant Operations"),
        ("CC-200", "Maintenance & MRO"),
        ("CC-300", "Warehouse & Logistics"),
        ("CC-400", "HSE & Safety"),
        ("CC-500", "IT & Automation"),
        ("CC-600", "Facilities & Fleet"),
    ]
    cc_map: dict[str, int] = {}
    for code, name in cc_specs:
        found = rpc.call("account.analytic.account", "search", [[["code", "=", code]]])
        if found:
            cc_id = found[0]
            rpc.call("account.analytic.account", "write", [[cc_id], {"name": name, "plan_id": plan_id}])
        else:
            cc_id = rpc.call(
                "account.analytic.account",
                "create",
                [{"code": code, "name": name, "plan_id": plan_id}],
            )
        cc_map[code] = cc_id

    print("Seeded 6 Analytic Cost Centers:", ", ".join(cc_map.keys()))
    return cc_map


def ensure_payment_terms(rpc: OdooRPC) -> dict[int, int]:
    term_map: dict[int, int] = {}
    for days, label in [(30, "30 Days"), (45, "45 Days"), (60, "60 Days")]:
        found = rpc.call("account.payment.term", "search", [[["name", "=", label]]])
        if found:
            term_map[days] = found[0]
        else:
            term_id = rpc.call(
                "account.payment.term",
                "create",
                [{
                    "name": label,
                    "line_ids": [[0, 0, {"value": "percent", "value_amount": 100.0, "nb_days": days}]],
                }],
            )
            term_map[days] = term_id
    return term_map


def seed_vendors(rpc: OdooRPC, term_map: dict[int, int]) -> dict[str, int]:
    vendor_specs = [
        # (ref, name, raw_city, country_code, terms_days, discount_pct, tier, tax_id)
        ("VND-001", "Al-Majd Industrial Piping Co.", "Dammam", "SA", 30, 0.02, "Strategic", "300112233400003"),
        ("VND-002", "Arabian Gulf Valves & Fittings", "Jubail", "SA", 45, 0.02, "Strategic", "300223344500003"),
        ("VND-003", "Riyadh Power & Controls Ltd.", "Riyadh", "SA", 30, 0.00, "Strategic", "300334455600003"),
        ("VND-004", "Jeddah Safety & PPE Trading", "jiddah", "SA", 30, 0.02, "Approved", "300445566700003"),
        ("VND-005", "Eastern Province Hydraulics", "Dammam", "SA", 45, 0.00, "Approved", "300556677800003"),
        ("VND-006", "Desert Horizon Heavy Parts", "Ryadh", "SA", 60, 0.00, "Probation", "300667788900003"),
        ("VND-007", "Gulf Emirates Instrumentation LLC", "Dubai", "AE", 30, 0.01, "Approved", "100445566700003"),
        ("VND-008", "Sinochem Industrial Imports", "Shanghai", "CN", 60, 0.00, "Probation", "913100007788990"),
    ]

    tag_ids: dict[str, int] = {}
    for tier in ["Strategic", "Approved", "Probation"]:
        t_name = f"Vendor Tier: {tier}"
        found = rpc.call("res.partner.category", "search", [[["name", "=", t_name]]])
        tag_ids[tier] = found[0] if found else rpc.call("res.partner.category", "create", [{"name": t_name}])

    vendor_map: dict[str, int] = {}
    for ref, name, city, c_code, days, disc, tier, vat in vendor_specs:
        c_id = rpc.call("res.country", "search", [[["code", "=", c_code]]])[0]
        vals = {
            "ref": ref,
            "name": name,
            "company_type": "company",
            "supplier_rank": 1,
            "city": city,
            "country_id": c_id,
            "vat": vat,
            "property_supplier_payment_term_id": term_map[days],
            "category_id": [[6, 0, [tag_ids[tier]]]],
            "comment": f"Vendor Tier: {tier} | Payment Terms: Net {days} | Early Payment Discount: {round(disc * 100)}%",
        }
        found = rpc.call("res.partner", "search", [[["ref", "=", ref]]])
        if found:
            v_id = found[0]
            rpc.call("res.partner", "write", [[v_id], vals])
        else:
            v_id = rpc.call("res.partner", "create", [vals])
        vendor_map[ref] = v_id

    print("Seeded 8 Suppliers across Strategic, Approved & Probation tiers.")
    return vendor_map


def seed_materials(rpc: OdooRPC, vendor_map: dict[str, int]) -> tuple[dict[str, int], int]:
    taxes = rpc.call(
        "account.tax",
        "search_read",
        [[["type_tax_use", "=", "purchase"], ["amount", "=", 15.0], ["price_include", "=", False]]],
        {"fields": ["id", "name"]},
    )
    vat15_id = taxes[0]["id"]

    mat_specs = [
        # (code, name, group, uom_label, std_cost, pref_vendor)
        ("MAT-101", "Carbon Steel Gate Valve 4-Inch", "Piping & Valves", "EA", 1450.00, "VND-001"),
        ("MAT-102", "Seamless Schedule-80 Pipe 6m", "Piping & Valves", "M", 420.00, "VND-001"),
        ("MAT-103", "Stainless Check Valve 2-Inch", "Piping & Valves", "EA", 890.00, "VND-002"),
        ("MAT-105", "High-Pressure Butterfly Valve", "Piping & Valves", "EA", 1980.00, "VND-008"),
        ("MAT-201", "Industrial PLC I/O Module 24VDC", "Electrical & Controls", "EA", 2650.00, "VND-003"),
        ("MAT-301", "Heavy-Duty Hydraulic Cylinder 250Bar", "Mechanical & MRO", "EA", 3200.00, "VND-006"),
        ("MAT-401", "H2S Multi-Gas Detector Kit", "HSE & Safety Gear", "SET", 4000.00, "VND-004"),
        ("MAT-501", "Managed Industrial Ethernet Switch", "IT & Field Network", "EA", 3100.00, "VND-007"),
    ]

    uom_units = rpc.call("uom.uom", "search", [[["name", "=", "Units"]]])
    uom_m = rpc.call("uom.uom", "search", [[["name", "=", "m"]]])

    product_map: dict[str, int] = {}
    for code, name, group_name, uom_code, cost, pref_v in mat_specs:
        cat_found = rpc.call("product.category", "search", [[["name", "=", group_name]]])
        cat_id = cat_found[0] if cat_found else rpc.call("product.category", "create", [{"name": group_name}])

        vals = {
            "default_code": code,
            "name": name,
            "detailed_type": "product",  # Storable product -> creates Inventory GRNs
            "purchase_method": "receive",  # 3-Way Match control: bill on received quantities
            "categ_id": cat_id,
            "standard_price": cost,
            "list_price": round(cost * 1.25, 2),
            "supplier_taxes_id": [[6, 0, [vat15_id]]],
        }
        found = rpc.call("product.product", "search", [[["default_code", "=", code]]])
        if found:
            prod_id = found[0]
            rpc.call("product.product", "write", [[prod_id], vals])
        else:
            if uom_code == "M" and uom_m:
                vals["uom_id"] = uom_m[0]
                vals["uom_po_id"] = uom_m[0]
            elif uom_units:
                vals["uom_id"] = uom_units[0]
                vals["uom_po_id"] = uom_units[0]
            prod_id = rpc.call("product.product", "create", [vals])

        # Register preferred vendor natively in product.supplierinfo (Vendor Pricelist)
        prod_info = rpc.call("product.product", "read", [[prod_id]], {"fields": ["product_tmpl_id", "seller_ids"]})[0]
        if not prod_info.get("seller_ids") and pref_v in vendor_map:
            rpc.call("product.supplierinfo", "create", [{
                "partner_id": vendor_map[pref_v],
                "product_tmpl_id": prod_info["product_tmpl_id"][0],
                "price": cost,
                "delay": 7,
            }])
        product_map[code] = prod_id

    print("Seeded 8 Storable Materials with 3-Way Match ('On received quantities') & 15% Saudi VAT.")
    return product_map, vat15_id


def seed_p2p_transactions(
    admin_rpc: OdooRPC,
    buyer_rpc: OdooRPC,
    warehouses: dict[str, dict[str, Any]],
    cc_map: dict[str, int],
    vendor_map: dict[str, int],
    product_map: dict[str, int],
    vat15_id: int,
) -> None:
    existing_pos = admin_rpc.call("purchase.order", "search", [[["partner_ref", "like", "GULF-SEED-"]]])
    if existing_pos:
        print(f"Found {len(existing_pos)} existing seeded Purchase Orders in Odoo; skipping duplicate transaction seed.")
        return

    bank_journals = admin_rpc.call("account.journal", "search", [[["type", "=", "bank"]]])
    bank_journal_id = bank_journals[0]

    scenarios = [
        # 1. Clean 3-Way Match + Full Bank Payment (Paid)
        {
            "seed_tag": "GULF-SEED-01",
            "use_buyer_only": False,
            "vendor": "VND-001",
            "cc": "CC-100",
            "material": "MAT-101",
            "warehouse": "Dammam",
            "po_date": "2026-10-05",
            "planned_date": "2026-10-12",
            "ordered_qty": 10,
            "po_price": 1450.00,
            "receive": True,
            "receipt_date": "2026-10-11",
            "received_qty": 10,
            "damaged_note_qty": 0,
            "bills": [
                {"ref": "INV-ALMAJD-2026-101", "date": "2026-10-14", "due": "2026-11-13", "qty": 10, "price": 1450.00, "pay_date": "2026-10-28"},
            ],
        },
        # 2. Clean 3-Way Match + Open Payable (Current aging bucket as-of 2026-12-09)
        {
            "seed_tag": "GULF-SEED-02",
            "use_buyer_only": False,
            "vendor": "VND-003",
            "cc": "CC-500",
            "material": "MAT-201",
            "warehouse": "Riyadh",
            "po_date": "2026-11-18",
            "planned_date": "2026-11-24",
            "ordered_qty": 6,
            "po_price": 2650.00,
            "receive": True,
            "receipt_date": "2026-11-23",
            "received_qty": 6,
            "damaged_note_qty": 0,
            "bills": [
                {"ref": "INV-RPC-2026-204", "date": "2026-11-25", "due": "2026-12-25", "qty": 6, "price": 2650.00, "pay_date": None},
            ],
        },
        # 3. Price Overcharge (Probation vendor bills 3,650 SAR vs 3,200 SAR PO contract price; 1-30 Days overdue)
        {
            "seed_tag": "GULF-SEED-03",
            "use_buyer_only": False,
            "vendor": "VND-006",
            "cc": "CC-200",
            "material": "MAT-301",
            "warehouse": "Riyadh",
            "po_date": "2026-09-15",
            "planned_date": "2026-09-22",
            "ordered_qty": 8,
            "po_price": 3200.00,
            "receive": True,
            "receipt_date": "2026-09-25",
            "received_qty": 8,
            "damaged_note_qty": 0,
            "bills": [
                {"ref": "INV-DESERT-2026-314", "date": "2026-09-26", "due": "2026-11-25", "qty": 8, "price": 3650.00, "pay_date": None},
            ],
        },
        # 4. Quantity Variance / Short Delivery (Ordered 20, Warehouse received 14, Vendor billed 20; 31-60 Days overdue)
        {
            "seed_tag": "GULF-SEED-04",
            "use_buyer_only": False,
            "vendor": "VND-008",
            "cc": "CC-200",
            "material": "MAT-105",
            "warehouse": "Jubail",
            "po_date": "2026-08-14",
            "planned_date": "2026-08-25",
            "ordered_qty": 20,
            "po_price": 1980.00,
            "receive": True,
            "receipt_date": "2026-08-29",
            "received_qty": 14,
            "damaged_note_qty": 2,
            "bills": [
                {"ref": "INV-SINO-2026-408", "date": "2026-08-30", "due": "2026-10-29", "qty": 20, "price": 1980.00, "pay_date": None},
            ],
        },
        # 5. Missing Goods Receipt (PO confirmed, Goods NOT received yet in warehouse, Vendor billed early; 61-90+ Days overdue)
        {
            "seed_tag": "GULF-SEED-05",
            "use_buyer_only": False,
            "vendor": "VND-005",
            "cc": "CC-300",
            "material": "MAT-102",
            "warehouse": "Dammam",
            "po_date": "2026-08-01",
            "planned_date": "2026-08-10",
            "ordered_qty": 25,
            "po_price": 420.00,
            "receive": False,
            "receipt_date": None,
            "received_qty": 0,
            "damaged_note_qty": 0,
            "bills": [
                {"ref": "INV-EPH-2026-512", "date": "2026-08-12", "due": "2026-09-26", "qty": 25, "price": 420.00, "pay_date": None},
            ],
        },
        # 6. Duplicate Vendor Invoice Attempt (Same PO & vendor_invoice_ref submitted twice!)
        {
            "seed_tag": "GULF-SEED-06",
            "use_buyer_only": False,
            "vendor": "VND-002",
            "cc": "CC-100",
            "material": "MAT-103",
            "warehouse": "Jubail",
            "po_date": "2026-10-20",
            "planned_date": "2026-10-27",
            "ordered_qty": 15,
            "po_price": 890.00,
            "receive": True,
            "receipt_date": "2026-10-26",
            "received_qty": 15,
            "damaged_note_qty": 0,
            "bills": [
                {"ref": "INV-AGV-2026-655", "date": "2026-10-28", "due": "2026-12-12", "qty": 15, "price": 890.00, "pay_date": "2026-11-15"},
                {"ref": "INV-AGV-2026-655", "date": "2026-11-04", "due": "2026-12-19", "qty": 15, "price": 890.00, "pay_date": None},
            ],
        },
        # 7. Unapproved PO Bypass (> 25,000 SAR submitted by Junior Buyer -> halted in 'to approve', yet vendor billed!)
        {
            "seed_tag": "GULF-SEED-07",
            "use_buyer_only": True,
            "vendor": "VND-004",
            "cc": "CC-400",
            "material": "MAT-401",
            "warehouse": "Jeddah",
            "po_date": "2026-11-10",
            "planned_date": "2026-11-18",
            "ordered_qty": 8,
            "po_price": 4000.00,  # 32,000 SAR > 25,000 SAR Manager Approval Threshold!
            "receive": False,
            "receipt_date": None,
            "received_qty": 0,
            "damaged_note_qty": 0,
            "bills": [
                {"ref": "INV-JPPE-2026-799", "date": "2026-11-14", "due": "2026-12-14", "qty": 8, "price": 4000.00, "pay_date": None},
            ],
        },
    ]

    for sc in scenarios:
        po_actor = buyer_rpc if sc["use_buyer_only"] else admin_rpc
        wh = warehouses[sc["warehouse"]]
        cc_id_str = str(cc_map[sc["cc"]])

        po_id = po_actor.call(
            "purchase.order",
            "create",
            [{
                "partner_id": vendor_map[sc["vendor"]],
                "partner_ref": sc["seed_tag"],
                "date_order": f"{sc['po_date']} 09:00:00",
                "date_planned": f"{sc['planned_date']} 12:00:00",
                "picking_type_id": wh["in_type_id"][0],
                "order_line": [[0, 0, {
                    "product_id": product_map[sc["material"]],
                    "product_qty": sc["ordered_qty"],
                    "price_unit": sc["po_price"],
                    "date_planned": f"{sc['planned_date']} 12:00:00",
                    "taxes_id": [[6, 0, [vat15_id]]],
                    "analytic_distribution": {cc_id_str: 100.0},
                }]],
            }],
        )

        # Confirm PO (Junior Buyer confirming >25k SAR stays in 'to approve'!)
        po_actor.call("purchase.order", "button_confirm", [[po_id]])
        po_info = admin_rpc.call("purchase.order", "read", [[po_id]], {"fields": ["name", "state", "order_line", "picking_ids"]})[0]
        po_line_id = po_info["order_line"][0]
        print(f"Created PO {po_info['name']} ({sc['seed_tag']}) -> state='{po_info['state']}'")

        # Validate Warehouse Goods Receipt if received
        if sc["receive"] and po_info["picking_ids"]:
            pick_id = po_info["picking_ids"][0]
            moves = admin_rpc.call("stock.move", "search_read", [[["picking_id", "=", pick_id]]], {"fields": ["id"]})
            for mv in moves:
                admin_rpc.call("stock.move", "write", [[mv["id"]], {"quantity": float(sc["received_qty"]), "picked": True}])

            res = admin_rpc.call("stock.picking", "button_validate", [[pick_id]])
            # If partial delivery triggers Odoo backorder wizard, process without backorder so variance stays visible
            if isinstance(res, dict) and res.get("res_model") == "stock.backorder.confirmation":
                wiz_id = res.get("res_id") or admin_rpc.call(
                    "stock.backorder.confirmation",
                    "create",
                    [{"pick_ids": [[6, 0, [pick_id]]]}],
                )
                admin_rpc.call(
                    "stock.backorder.confirmation",
                    "process_cancel_backorder",
                    [[wiz_id]],
                    {"context": res.get("context", {})},
                )
            pick_vals: dict[str, Any] = {
                "date_done": f"{sc['receipt_date']} 14:30:00",
                "origin": po_info["name"],
            }
            if sc["damaged_note_qty"] > 0:
                pick_vals["note"] = f"Quality inspection: {sc['damaged_note_qty']} units damaged on arrival."
            admin_rpc.call("stock.picking", "write", [[pick_id], pick_vals])

        # Create & Post Vendor Bill(s)
        for bill in sc["bills"]:
            line_vals: dict[str, Any] = {
                "product_id": product_map[sc["material"]],
                "quantity": float(bill["qty"]),
                "price_unit": float(bill["price"]),
                "tax_ids": [[6, 0, [vat15_id]]],
                "analytic_distribution": {cc_id_str: 100.0},
            }
            if po_info["state"] in ("purchase", "done"):
                line_vals["purchase_line_id"] = po_line_id

            bill_id = admin_rpc.call(
                "account.move",
                "create",
                [{
                    "move_type": "in_invoice",
                    "partner_id": vendor_map[sc["vendor"]],
                    "ref": bill["ref"],
                    "invoice_origin": po_info["name"],
                    "invoice_date": bill["date"],
                    "invoice_date_due": bill["due"],
                    "invoice_line_ids": [[0, 0, line_vals]],
                }],
            )
            admin_rpc.call("account.move", "action_post", [[bill_id]])

            if bill["pay_date"]:
                ctx = {"active_model": "account.move", "active_ids": [bill_id]}
                wiz_id = admin_rpc.call(
                    "account.payment.register",
                    "create",
                    [{"journal_id": bank_journal_id, "payment_date": bill["pay_date"]}],
                    {"context": ctx},
                )
                admin_rpc.call("account.payment.register", "action_create_payments", [[wiz_id]], {"context": ctx})


def main() -> None:
    ensure_database_and_modules()
    admin_rpc = OdooRPC(ODOO_URL, ODOO_DB, ADMIN_LOGIN, ADMIN_PW)
    configure_company_and_settings(admin_rpc)
    buyer_rpc = OdooRPC(ODOO_URL, ODOO_DB, BUYER_LOGIN, BUYER_PW)

    warehouses = seed_warehouses(admin_rpc)
    cc_map = seed_cost_centers(admin_rpc)
    term_map = ensure_payment_terms(admin_rpc)
    vendor_map = seed_vendors(admin_rpc, term_map)
    product_map, vat15_id = seed_materials(admin_rpc, vendor_map)
    seed_p2p_transactions(admin_rpc, buyer_rpc, warehouses, cc_map, vendor_map, product_map, vat15_id)

    print("\nOdoo 17 ERP Seeding Complete!")
    print(f"  Web UI : {ODOO_URL}")
    print(f"  DB     : {ODOO_DB}")
    print(f"  Admin  : {ADMIN_LOGIN} / {ADMIN_PW}")
    print(f"  Buyer  : {BUYER_LOGIN} / {BUYER_PW}  (POs > 25,000 SAR require Admin approval)")


if __name__ == "__main__":
    main()
