import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

class InternalSpendUtilization(Document):
    def validate(self):
        self.sync_from_source()
        self.calculate_quantities()

    def sync_from_source(self):
        if self.source_type == "AP Purchase Order" and self.purchase_order:
            details = get_source_utilization_details("AP Purchase Order", self.purchase_order)
            for k in ("company", "department", "vendor", "total_amount", "item_or_service_name", "total_qty"):
                if not self.get(k) and details.get(k):
                    self.set(k, details.get(k))
        elif self.source_type == "Vendor Invoice Claim" and self.vendor_invoice_claim:
            details = get_source_utilization_details("Vendor Invoice Claim", self.vendor_invoice_claim)
            for k in ("company", "vendor", "total_amount", "item_or_service_name", "total_qty"):
                if not self.get(k) and details.get(k):
                    self.set(k, details.get(k))

    def calculate_quantities(self):
        if self.utilization_type != "Physical Item / Asset":
            self.total_allocated_qty = 0
            self.remaining_qty = 0
            return
        allocated = sum(flt(r.qty_given) for r in (self.allocations or []))
        self.total_allocated_qty = allocated
        self.remaining_qty = flt(self.total_qty) - allocated
        if flt(self.total_qty) > 0 and allocated > flt(self.total_qty):
            frappe.throw(_("Total Allocated Qty ({0}) cannot exceed Total Qty ({1}).").format(allocated, self.total_qty))


@frappe.whitelist()
def get_source_utilization_details(source_type: str, source_name: str):
    """Auto-fetches company, vendor, department, amount, item summary, and qty from PO or Vendor Invoice Claim."""
    if not source_name:
        return {}
    if source_type == "AP Purchase Order" and frappe.db.exists("AP Purchase Order", source_name):
        po = frappe.get_doc("AP Purchase Order", source_name)
        items = po.get("items") or []
        item_names = ", ".join([r.get("item_name") or r.get("description") or "Item" for r in items if r.get("item_name") or r.get("description")])[:140]
        total_qty = sum(flt(r.get("qty")) for r in items)
        return {
            "company": po.get("company_entity"),
            "department": po.get("spoc_department"),
            "vendor": po.get("vendor"),
            "total_amount": flt(po.get("grand_total")),
            "item_or_service_name": item_names or po.get("service_type") or source_name,
            "total_qty": total_qty,
        }
    if source_type == "Vendor Invoice Claim" and frappe.db.exists("Vendor Invoice Claim", source_name):
        vi = frappe.get_doc("Vendor Invoice Claim", source_name)
        items = vi.get("items") or []
        item_names = ", ".join([r.get("remarks") or r.get("service_type") or r.get("vendor_category") or "Bill" for r in items])[:140]
        return {
            "company": vi.get("company"),
            "vendor": vi.get("vendor"),
            "total_amount": flt(vi.get("total_invoice_amount") or vi.get("base_amount")),
            "item_or_service_name": item_names or vi.get("service_type") or source_name,
            "total_qty": len(items) or 1,
        }
    return {}
