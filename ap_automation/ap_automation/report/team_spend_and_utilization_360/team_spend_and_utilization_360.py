import frappe
from frappe.utils import flt

def execute(filters=None):
    filters = filters or {}
    columns = [
        {"label": "Utilization ID", "fieldname": "name", "fieldtype": "Link", "options": "Internal Spend Utilization", "width": 170},
        {"label": "Date", "fieldname": "creation_date", "fieldtype": "Date", "width": 100},
        {"label": "Company", "fieldname": "company", "fieldtype": "Link", "options": "Company", "width": 150},
        {"label": "Department / Team", "fieldname": "department", "fieldtype": "Link", "options": "Department", "width": 140},
        {"label": "Type", "fieldname": "utilization_type", "fieldtype": "Data", "width": 150},
        {"label": "Source", "fieldname": "source_type", "fieldtype": "Data", "width": 120},
        {"label": "PO #", "fieldname": "purchase_order", "fieldtype": "Link", "options": "AP Purchase Order", "width": 140},
        {"label": "Invoice #", "fieldname": "vendor_invoice_claim", "fieldtype": "Link", "options": "Vendor Invoice Claim", "width": 140},
        {"label": "Vendor", "fieldname": "vendor", "fieldtype": "Link", "options": "Supplier", "width": 150},
        {"label": "Item / Service", "fieldname": "item_or_service_name", "fieldtype": "Data", "width": 180},
        {"label": "Total Spend", "fieldname": "total_amount", "fieldtype": "Currency", "width": 120},
        {"label": "Total Qty", "fieldname": "total_qty", "fieldtype": "Float", "width": 85},
        {"label": "Allocated Qty", "fieldname": "total_allocated_qty", "fieldtype": "Float", "width": 95},
        {"label": "Remaining Qty", "fieldname": "remaining_qty", "fieldtype": "Float", "width": 95},
        {"label": "Allocated To (Employees / Locations)", "fieldname": "allocated_summary", "fieldtype": "Data", "width": 240},
    ]

    conds = {}
    for f in ("company", "department", "utilization_type", "vendor", "purchase_order", "vendor_invoice_claim"):
        if filters.get(f):
            conds[f] = filters[f]

    rows = frappe.get_all(
        "Internal Spend Utilization",
        filters=conds,
        fields=["name", "creation", "company", "department", "utilization_type", "source_type", "purchase_order", "vendor_invoice_claim", "vendor", "item_or_service_name", "total_amount", "total_qty", "total_allocated_qty", "remaining_qty"],
        order_by="modified desc"
    )

    data = []
    for r in rows:
        c_date = str(r.creation)[:10] if r.creation else ""
        if filters.get("from_date") and c_date < filters["from_date"]:
            continue
        if filters.get("to_date") and c_date > filters["to_date"]:
            continue
        lines = frappe.get_all(
            "Internal Utilization Line",
            filters={"parent": r.name},
            fields=["employee_name", "allocated_to_employee", "location_or_desk", "qty_given"]
        )
        parts = []
        for l in lines:
            who = l.employee_name or l.allocated_to_employee or l.location_or_desk or "-"
            if l.qty_given:
                parts.append(f"{who} ({l.qty_given:g})")
            else:
                parts.append(who)
        r["creation_date"] = c_date
        r["allocated_summary"] = ", ".join(parts) if parts else "-"
        data.append(r)

    total_spend = sum(flt(d.get("total_amount")) for d in data)
    total_alloc = sum(flt(d.get("total_allocated_qty")) for d in data)
    total_rem = sum(flt(d.get("remaining_qty")) for d in data)
    summary = [
        {"value": total_spend, "label": "Total Spend Tracked", "datatype": "Currency"},
        {"value": total_alloc, "label": "Total Qty Allocated", "datatype": "Float"},
        {"value": total_rem, "label": "Pending / In-Stock Qty", "datatype": "Float"},
    ]
    return columns, data, None, None, summary
