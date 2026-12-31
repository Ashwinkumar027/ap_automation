import json
from typing import Any, Dict, Optional
import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime

CHECKER_ENTITY_ROLES = {
    "Receptionist",
    "Admin L1 Approver",
    "Admin L2 Approver",
    "Admin Manager",
    "Accounts L1 Auditor",
    "Accounts User",
    "Accounts Manager",
    "Accounts Director",
    "AP Director",
    "System Manager",
}

SUPPORTED_DOCTYPES = {
    "Employee Reimbursement Claim": {
        "child_table": "expense_lines",
        "child_doctype": "Employee Reimbursement Line",
        "batch_field": "weekly_audit_batch",
        "batch_doctype": "Weekly Accounts Audit Batch",
        "batch_item_link_field": "claim_id",
        "locked_statuses": {"Paid", "Cancelled", "Settled"},
        "locked_batch_statuses": {"Approved for Payment", "Paid", "Queued for Payment Release"},
    },
    "Vendor Invoice Claim": {
        "child_table": "items",
        "child_doctype": "Vendor Invoice Item",
        "batch_field": "batch_id",
        "batch_doctype": "Weekly Vendor Payment Batch",
        "batch_item_link_field": "invoice_claim",
        "locked_statuses": {"Paid", "Cancelled", "Settled"},
        "locked_batch_statuses": {"Approved for Payment", "Paid", "Queued for Payment Release", "Disbursed"},
    },
    "Admin Weekly Vendor Claim": {
        "child_table": "vendor_lines",
        "child_doctype": "Admin Vendor Claim Item",
        "batch_field": None,
        "batch_doctype": None,
        "batch_item_link_field": None,
        "locked_statuses": {"Paid", "Cancelled", "Settled"},
        "locked_batch_statuses": set(),
    },
}


def _assert_checker_role() -> None:
    user = frappe.session.user if getattr(frappe, "session", None) else "Administrator"
    if user == "Administrator":
        return
    roles = set(frappe.get_roles(user) or [])
    if not roles.intersection(CHECKER_ENTITY_ROLES):
        frappe.throw(
            _("Unauthorized: Only Reception, Admin, or Accounts Checkers can change the Company / Entity on a claim."),
            title=_("Permission Denied"),
            exc=frappe.PermissionError,
        )


def _detach_from_open_batch(batch_doctype: str, batch_name: str, link_field: str, claim_name: str) -> Optional[str]:
    if not batch_doctype or not batch_name or not frappe.db.exists(batch_doctype, batch_name):
        return None
    batch = frappe.get_doc(batch_doctype, batch_name)
    original_len = len(batch.items or [])
    batch.items = [it for it in (batch.items or []) if getattr(it, link_field, None) != claim_name]
    if len(batch.items) == original_len:
        return None
    # Recalculate batch totals cleanly
    if hasattr(batch, "total_claims_count"):
        batch.total_claims_count = len(batch.items)
    if hasattr(batch, "total_invoices_count"):
        batch.total_invoices_count = len(batch.items)
    if hasattr(batch, "total_sanctioned_amount"):
        batch.total_sanctioned_amount = round(
            sum(flt(getattr(it, "sanctioned_amount", 0.0)) for it in batch.items if getattr(it, "status", "") != "Disputed / Excluded"),
            2,
        )
    if hasattr(batch, "total_payable_amount"):
        batch.total_payable_amount = round(
            sum(flt(getattr(it, "net_payable_amount", 0.0)) for it in batch.items if getattr(it, "status", "") != "Disputed / Excluded"),
            2,
        )
    batch.flags.ignore_validate = True
    batch.save(ignore_permissions=True)
    return batch_name


@frappe.whitelist()
def change_claim_entity(
    doctype: str,
    docname: str,
    new_company: str,
    reason: str,
    apply_to_all_lines: int = 1,
    line_updates: Any = None,
) -> Dict[str, Any]:
    """
    Allows authorized Checkers (Receptionist, Admin L1/L2, Accounts L1, Accounts Director, System Manager)
    to correct the Company / Entity on an AP claim without rejecting it back to the submitter.
    Preserves HRMS Employee.company untouched and protects Paid/Approved Weekly Batches.
    """
    _assert_checker_role()

    if doctype not in SUPPORTED_DOCTYPES:
        frappe.throw(_("Entity correction is not supported for DocType '{0}'.").format(doctype))
    if not docname or not frappe.db.exists(doctype, docname):
        frappe.throw(_("{0} '{1}' not found.").format(doctype, docname))
    if not new_company or not frappe.db.exists("Company", new_company):
        frappe.throw(_("Please select a valid Company / Entity."))
    reason_clean = (reason or "").strip()
    if len(reason_clean) < 5:
        frappe.throw(_("Please enter a short reason for changing the Entity (minimum 5 characters)."))

    cfg = SUPPORTED_DOCTYPES[doctype]
    doc = frappe.get_doc(doctype, docname)
    old_company = getattr(doc, "company", None) or ""
    status = getattr(doc, "status", "") or ""

    if status in cfg["locked_statuses"]:
        frappe.throw(
            _("Cannot change Entity on {0} '{1}' because its status is '{2}'.").format(doctype, docname, status),
            title=_("Entity Change Blocked"),
        )

    # Batch-integrity guard
    detached_batch = None
    batch_field = cfg["batch_field"]
    batch_doctype = cfg["batch_doctype"]
    if batch_field and getattr(doc, batch_field, None):
        b_name = getattr(doc, batch_field)
        b_status = frappe.db.get_value(batch_doctype, b_name, "status") if frappe.db.exists(batch_doctype, b_name) else None
        if b_status in cfg["locked_batch_statuses"]:
            frappe.throw(
                _("Cannot change Entity because this claim is already inside {0} '{1}' (Status: {2}).").format(
                    batch_doctype, b_name, b_status
                ),
                title=_("Batch Locked"),
            )
        if b_name and old_company != new_company:
            detached_batch = _detach_from_open_batch(batch_doctype, b_name, cfg["batch_item_link_field"], docname)
            frappe.db.set_value(doctype, docname, batch_field, "", update_modified=False)

    # Update parent company directly (works cleanly even when docstatus == 1)
    frappe.db.set_value(doctype, docname, "company", new_company, update_modified=True)

    # Update child rows' company if the child DocType has a company column
    child_dt = cfg["child_doctype"]
    child_table = cfg["child_table"]
    updated_lines = 0
    if frappe.db.has_column(child_dt, "company"):
        rows = getattr(doc, child_table, None) or []
        parsed_line_updates = json.loads(line_updates) if isinstance(line_updates, str) else (line_updates or [])
        if parsed_line_updates and isinstance(parsed_line_updates, list):
            row_by_name = {r.name: r for r in rows}
            for lu in parsed_line_updates:
                r = row_by_name.get(lu.get("name"))
                target_co = (lu.get("company") or "").strip()
                if r and target_co and frappe.db.exists("Company", target_co):
                    frappe.db.set_value(child_dt, r.name, "company", target_co, update_modified=False)
                    updated_lines += 1
        elif cint(apply_to_all_lines):
            for r in rows:
                frappe.db.set_value(child_dt, r.name, "company", new_company, update_modified=False)
                updated_lines += 1

    # Forensic Audit Trail + Comment
    user = frappe.session.user
    now_ts = now_datetime()
    trail_note = f"Entity changed from '{old_company or 'None'}' to '{new_company}' by {user}. Reason: {reason_clean}"
    if detached_batch:
        trail_note += f" (Auto-detached from open {batch_doctype} {detached_batch})"

    if frappe.get_meta(doctype).has_field("approval_trail"):
        fresh_doc = frappe.get_doc(doctype, docname)
        fresh_doc.append(
            "approval_trail",
            {
                "level_number": 0,
                "level_name": "Entity / Company Correction (Checker)",
                "action_taken_by": user,
                "action": "VERIFIED",
                "action_timestamp": now_ts,
                "remarks": trail_note,
            },
        )
        fresh_doc.company = new_company
        fresh_doc.flags.ignore_validate = True
        fresh_doc.flags.ignore_validate_update_after_submit = True
        fresh_doc.save(ignore_permissions=True)
        frappe.db.set_value(doctype, docname, "company", new_company, update_modified=False)

    frappe.get_doc(doctype, docname).add_comment("Comment", f"🏢 <b>Entity Changed:</b> {frappe.utils.escape_html(trail_note)}")

    return {
        "status": "SUCCESS",
        "doctype": doctype,
        "docname": docname,
        "old_company": old_company,
        "new_company": new_company,
        "updated_lines": updated_lines,
        "detached_batch": detached_batch,
        "message": _("Entity updated to '{0}' successfully.").format(new_company),
    }
