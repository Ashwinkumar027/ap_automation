# -*- coding: utf-8 -*-
# Copyright (c) 2026, Quantique and contributors
# Central 3-Layer Master Auto-Sync Service for AP Automation
# Keeps open Draft/Returned AP documents automatically in sync with Employee, Supplier, and Bank Account masters
# without ever modifying Submitted, Approved, or Paid records.

import json
import frappe
from frappe.utils import cstr


EDITABLE_STATUSES = {
    "",
    "Draft",
    "Not Saved",
    "Rejected",
    "Disputed",
    "Pending Employee Resubmission",
}


def _is_editable_draft(doc) -> bool:
    if not doc:
        return False
    if getattr(doc, "docstatus", 0) != 0:
        return False
    st = cstr(getattr(doc, "status", "") or "").strip()
    return (st in EDITABLE_STATUSES) or st.startswith("Returned")


def _resolve_ifsc(*candidates) -> str:
    try:
        from ap_automation.services.hrms_hierarchy_service import resolve_employee_ifsc
        return resolve_employee_ifsc(*candidates) or ""
    except Exception:
        for val in candidates:
            s = cstr(val or "").strip().upper()
            if s:
                return s
        return ""


def _get_live_employee_profile(emp_id: str) -> dict:
    if not emp_id or not frappe.db.exists("Employee", emp_id):
        return {}

    emp_fields = ["name", "employee_name", "company", "department", "reports_to", "bank_name", "bank_ac_no", "ifsc_code", "user_id"]
    if frappe.db.has_column("Employee", "custom_ifsc_code"):
        emp_fields.append("custom_ifsc_code")

    emp = frappe.db.get_value("Employee", emp_id, emp_fields, as_dict=True) or {}
    if not emp:
        return {}

    ifsc = _resolve_ifsc(emp.get("custom_ifsc_code"), emp.get("ifsc_code"))
    mgr_id = emp.get("reports_to") or ""
    mgr_user_id = ""
    mgr_name = ""
    if mgr_id:
        mgr = frappe.db.get_value("Employee", mgr_id, ["employee_name", "user_id"], as_dict=True) or {}
        mgr_user_id = mgr.get("user_id") or ""
        mgr_name = mgr.get("employee_name") or ""

    return {
        "employee": emp.get("name") or emp_id,
        "employee_name": emp.get("employee_name") or "",
        "company": emp.get("company") or "",
        "department": emp.get("department") or "",
        "bank_name": emp.get("bank_name") or "",
        "bank_account_number": cstr(emp.get("bank_ac_no") or "").strip(),
        "bank_ifsc_code": ifsc,
        "reporting_manager": mgr_id,
        "reporting_manager_name": mgr_name,
        "manager_user_id": mgr_user_id,
        "user_id": emp.get("user_id") or "",
    }


def _get_live_vendor_and_bank(supplier_id: str) -> dict:
    if not supplier_id or not frappe.db.exists("Supplier", supplier_id):
        return {}

    sup_fields = ["name", "supplier_name"]
    for col in ("gstin", "email_id", "mobile_no"):
        if frappe.db.has_column("Supplier", col):
            sup_fields.append(col)
    sup = frappe.db.get_value("Supplier", supplier_id, sup_fields, as_dict=True) or {}

    ba_fields = ["name", "account_name", "bank", "bank_account_no", "branch_code", "is_default"]
    for col in ("approval_status", "penny_drop_status", "bank_proof_attachment"):
        if frappe.db.has_column("Bank Account", col):
            ba_fields.append(col)

    ba = None
    # Prefer Approved / Active bank account (default first)
    if frappe.db.has_column("Bank Account", "approval_status"):
        approved = frappe.get_all(
            "Bank Account",
            filters={"party_type": "Supplier", "party": supplier_id, "approval_status": "Approved / Active"},
            fields=ba_fields,
            order_by="is_default desc, modified desc",
            limit=1,
        )
        if approved:
            ba = approved[0]

    if not ba:
        any_ba = frappe.get_all(
            "Bank Account",
            filters={"party_type": "Supplier", "party": supplier_id},
            fields=ba_fields,
            order_by="is_default desc, modified desc",
            limit=1,
        )
        if any_ba:
            ba = any_ba[0]

    ba = ba or {}
    return {
        "vendor": supplier_id,
        "vendor_name": sup.get("supplier_name") or supplier_id,
        "vendor_gstin": sup.get("gstin") or "",
        "vendor_email": sup.get("email_id") or "",
        "vendor_mobile": sup.get("mobile_no") or "",
        "bank_name": ba.get("bank") or "",
        "bank_beneficiary_name": ba.get("account_name") or sup.get("supplier_name") or "",
        "bank_account_number": cstr(ba.get("bank_account_no") or "").strip(),
        "bank_ifsc_code": cstr(ba.get("branch_code") or "").strip().upper(),
        "penny_drop_status": ba.get("penny_drop_status") or ("VERIFIED" if ba.get("approval_status") == "Approved / Active" else "UNVERIFIED"),
        "approval_status": ba.get("approval_status") or "",
        "bank_proof_attachment": ba.get("bank_proof_attachment") or "",
    }


# ==============================================================================
# LAYER 1: LIVE RE-FETCH ON BEFORE_VALIDATE (DRAFT / UNSAVED / RETURNED DOCS)
# ==============================================================================

def sync_employee_reimbursement_before_validate(doc, method=None):
    if not _is_editable_draft(doc) or not getattr(doc, "employee", None):
        return
    try:
        prof = _get_live_employee_profile(doc.employee)
        if not prof:
            return
        if prof["employee_name"]:
            doc.employee_name = prof["employee_name"]
        if prof["company"]:
            doc.company = prof["company"]
        if prof["department"]:
            doc.department = prof["department"]
        if prof["bank_name"]:
            doc.bank_name = prof["bank_name"]
        if prof["bank_account_number"]:
            doc.bank_account_number = prof["bank_account_number"]
        if prof["bank_ifsc_code"]:
            doc.bank_ifsc_code = prof["bank_ifsc_code"]
        if prof["reporting_manager"] and hasattr(doc, "reporting_manager"):
            doc.reporting_manager = prof["reporting_manager"]
        if prof["manager_user_id"] and hasattr(doc, "manager_user_id"):
            doc.manager_user_id = prof["manager_user_id"]
    except Exception:
        pass


def sync_pre_travel_before_validate(doc, method=None):
    if not _is_editable_draft(doc) or not getattr(doc, "employee", None):
        return
    try:
        prof = _get_live_employee_profile(doc.employee)
        if not prof:
            return
        if prof["employee_name"]:
            doc.employee_name = prof["employee_name"]
        if prof["company"]:
            doc.company = prof["company"]
        if prof["department"]:
            doc.department = prof["department"]
        if prof["reporting_manager"]:
            doc.reporting_manager = prof["reporting_manager"]
        if prof["reporting_manager_name"] and hasattr(doc, "reporting_manager_name"):
            doc.reporting_manager_name = prof["reporting_manager_name"]
        if prof["manager_user_id"] and hasattr(doc, "manager_user_id"):
            doc.manager_user_id = prof["manager_user_id"]
    except Exception:
        pass


def sync_petty_cash_before_validate(doc, method=None):
    if not _is_editable_draft(doc) or not getattr(doc, "custodian", None):
        return
    try:
        prof = _get_live_employee_profile(doc.custodian)
        if not prof:
            return
        if prof["bank_name"] and hasattr(doc, "bank_name"):
            doc.bank_name = prof["bank_name"]
        if prof["bank_account_number"] and hasattr(doc, "custodian_bank_account"):
            doc.custodian_bank_account = prof["bank_account_number"]
        if prof["bank_ifsc_code"] and hasattr(doc, "custodian_ifsc_code"):
            doc.custodian_ifsc_code = prof["bank_ifsc_code"]
    except Exception:
        pass


def sync_event_advance_before_validate(doc, method=None):
    if not _is_editable_draft(doc) or not getattr(doc, "spoc", None):
        return
    try:
        emp_id = frappe.db.get_value("Employee", {"user_id": doc.spoc}, "name")
        if not emp_id:
            return
        prof = _get_live_employee_profile(emp_id)
        if not prof:
            return
        if prof["employee_name"] and hasattr(doc, "spoc_name"):
            doc.spoc_name = prof["employee_name"]
        if prof["bank_name"] and hasattr(doc, "bank_name"):
            doc.bank_name = prof["bank_name"]
        if prof["bank_account_number"] and hasattr(doc, "bank_account_number"):
            doc.bank_account_number = prof["bank_account_number"]
        if prof["bank_ifsc_code"] and hasattr(doc, "bank_ifsc_code"):
            doc.bank_ifsc_code = prof["bank_ifsc_code"]
    except Exception:
        pass


def sync_vendor_invoice_before_validate(doc, method=None):
    if not _is_editable_draft(doc):
        return
    try:
        cache = {}

        def _fetch(v):
            if v not in cache:
                cache[v] = _get_live_vendor_and_bank(v)
            return cache[v]

        if getattr(doc, "vendor", None):
            info = _fetch(doc.vendor)
            if info:
                if info["vendor_name"]:
                    doc.vendor_name = info["vendor_name"]
                if info["vendor_gstin"]:
                    doc.vendor_gstin = info["vendor_gstin"]
                if info["bank_name"]:
                    doc.bank_name = info["bank_name"]
                if info["bank_account_number"]:
                    doc.bank_account_number = info["bank_account_number"]
                if info["bank_ifsc_code"]:
                    doc.bank_ifsc_code = info["bank_ifsc_code"]
                if info["bank_proof_attachment"] and not getattr(doc, "bank_proof_attachment", None):
                    doc.bank_proof_attachment = info["bank_proof_attachment"]

        for row in getattr(doc, "items", None) or []:
            v = getattr(row, "vendor", None)
            if not v:
                continue
            info = _fetch(v)
            if not info:
                continue
            if info["vendor_name"]:
                row.vendor_name = info["vendor_name"]
            if info["vendor_gstin"] and hasattr(row, "vendor_gstin"):
                row.vendor_gstin = info["vendor_gstin"]
            if info["bank_beneficiary_name"] and hasattr(row, "bank_beneficiary_name"):
                row.bank_beneficiary_name = info["bank_beneficiary_name"]
            if info["bank_account_number"]:
                row.bank_account_number = info["bank_account_number"]
            if info["bank_ifsc_code"]:
                row.bank_ifsc_code = info["bank_ifsc_code"]
            if info["penny_drop_status"] and hasattr(row, "penny_drop_status"):
                row.penny_drop_status = info["penny_drop_status"]
            if info["bank_proof_attachment"] and not getattr(row, "bank_proof_attachment", None):
                row.bank_proof_attachment = info["bank_proof_attachment"]
    except Exception:
        pass


def sync_admin_weekly_vendor_before_validate(doc, method=None):
    if not _is_editable_draft(doc):
        return
    try:
        cache = {}
        for row in getattr(doc, "vendor_lines", None) or []:
            v = getattr(row, "vendor", None)
            if not v:
                continue
            if v not in cache:
                cache[v] = _get_live_vendor_and_bank(v)
            info = cache[v]
            if not info:
                continue
            if info["vendor_name"]:
                row.vendor_name = info["vendor_name"]
            if info["bank_beneficiary_name"] and hasattr(row, "bank_beneficiary_name"):
                row.bank_beneficiary_name = info["bank_beneficiary_name"]
            if info["bank_account_number"]:
                row.bank_account_number = info["bank_account_number"]
            if info["bank_ifsc_code"]:
                row.bank_ifsc_code = info["bank_ifsc_code"]
            if info["penny_drop_status"] and hasattr(row, "penny_drop_status"):
                row.penny_drop_status = info["penny_drop_status"]
            if info["bank_proof_attachment"] and not getattr(row, "bank_proof_attachment", None):
                row.bank_proof_attachment = info["bank_proof_attachment"]
    except Exception:
        pass


def sync_ap_purchase_order_before_validate(doc, method=None):
    if not _is_editable_draft(doc) or not getattr(doc, "vendor", None):
        return
    try:
        info = _get_live_vendor_and_bank(doc.vendor)
        if not info:
            return
        if info["vendor_name"]:
            doc.vendor_name = info["vendor_name"]
        if info["vendor_gstin"]:
            doc.vendor_gstin = info["vendor_gstin"]
        if info["vendor_email"] and not getattr(doc, "vendor_email", None):
            doc.vendor_email = info["vendor_email"]
        if info["vendor_mobile"] and not getattr(doc, "vendor_mobile", None):
            doc.vendor_mobile = info["vendor_mobile"]
    except Exception:
        pass


# ==============================================================================
# LAYER 2: PROACTIVE ON_UPDATE HOOKS ON MASTERS (EMPLOYEE / SUPPLIER / BANK)
# ==============================================================================

def _draft_status_filter():
    return ["in", ["", "Draft", "Not Saved", "Rejected", "Disputed", "Returned", "Returned to Employee", "Returned for Correction", "Returned to SPOC", "Returned to Submitter"]]


def on_employee_update(doc, method=None):
    """Push live Employee master updates to all open Draft/Returned AP claims."""
    try:
        prof = _get_live_employee_profile(doc.name)
        if not prof:
            return

        # 1. Employee Reimbursement Claim
        if frappe.db.exists("DocType", "Employee Reimbursement Claim"):
            erc_names = frappe.get_all(
                "Employee Reimbursement Claim",
                filters={"employee": doc.name, "docstatus": 0, "status": _draft_status_filter()},
                pluck="name",
            )
            erc_updates = {}
            for k in ("employee_name", "company", "department", "bank_name", "bank_account_number", "bank_ifsc_code", "reporting_manager", "manager_user_id"):
                if prof.get(k) and frappe.db.has_column("Employee Reimbursement Claim", k):
                    erc_updates[k] = prof[k]
            if erc_updates:
                for n in erc_names:
                    frappe.db.set_value("Employee Reimbursement Claim", n, erc_updates, update_modified=False)

        # 2. Pre Travel Request
        if frappe.db.exists("DocType", "Pre Travel Request"):
            pt_names = frappe.get_all(
                "Pre Travel Request",
                filters={"employee": doc.name, "docstatus": 0, "status": _draft_status_filter()},
                pluck="name",
            )
            pt_updates = {}
            for k in ("employee_name", "company", "department", "reporting_manager", "reporting_manager_name", "manager_user_id"):
                if prof.get(k) and frappe.db.has_column("Pre Travel Request", k):
                    pt_updates[k] = prof[k]
            if pt_updates:
                for n in pt_names:
                    frappe.db.set_value("Pre Travel Request", n, pt_updates, update_modified=False)

        # 3. Petty Cash Entry
        if frappe.db.exists("DocType", "Petty Cash Entry"):
            pc_names = frappe.get_all(
                "Petty Cash Entry",
                filters={"custodian": doc.name, "docstatus": 0, "status": _draft_status_filter()},
                pluck="name",
            )
            pc_updates = {}
            if prof.get("bank_name") and frappe.db.has_column("Petty Cash Entry", "bank_name"):
                pc_updates["bank_name"] = prof["bank_name"]
            if prof.get("bank_account_number") and frappe.db.has_column("Petty Cash Entry", "custodian_bank_account"):
                pc_updates["custodian_bank_account"] = prof["bank_account_number"]
            if prof.get("bank_ifsc_code") and frappe.db.has_column("Petty Cash Entry", "custodian_ifsc_code"):
                pc_updates["custodian_ifsc_code"] = prof["bank_ifsc_code"]
            if pc_updates:
                for n in pc_names:
                    frappe.db.set_value("Petty Cash Entry", n, pc_updates, update_modified=False)

        # 4. Event Advance Request (matched by user_id -> spoc)
        if prof.get("user_id") and frappe.db.exists("DocType", "Event Advance Request"):
            ea_names = frappe.get_all(
                "Event Advance Request",
                filters={"spoc": prof["user_id"], "docstatus": 0, "status": _draft_status_filter()},
                pluck="name",
            )
            ea_updates = {}
            if prof.get("employee_name") and frappe.db.has_column("Event Advance Request", "spoc_name"):
                ea_updates["spoc_name"] = prof["employee_name"]
            if prof.get("bank_name") and frappe.db.has_column("Event Advance Request", "bank_name"):
                ea_updates["bank_name"] = prof["bank_name"]
            if prof.get("bank_account_number") and frappe.db.has_column("Event Advance Request", "bank_account_number"):
                ea_updates["bank_account_number"] = prof["bank_account_number"]
            if prof.get("bank_ifsc_code") and frappe.db.has_column("Event Advance Request", "bank_ifsc_code"):
                ea_updates["bank_ifsc_code"] = prof["bank_ifsc_code"]
            if ea_updates:
                for n in ea_names:
                    frappe.db.set_value("Event Advance Request", n, ea_updates, update_modified=False)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "AP Master Sync: on_employee_update")


def _push_vendor_and_bank_to_open_drafts(supplier_id: str):
    if not supplier_id:
        return
    info = _get_live_vendor_and_bank(supplier_id)
    if not info:
        return

    # 1. AP Purchase Order (Draft)
    if frappe.db.exists("DocType", "AP Purchase Order"):
        po_names = frappe.get_all(
            "AP Purchase Order",
            filters={"vendor": supplier_id, "docstatus": 0, "status": _draft_status_filter()},
            pluck="name",
        )
        po_updates = {}
        for k in ("vendor_name", "vendor_gstin"):
            if info.get(k) and frappe.db.has_column("AP Purchase Order", k):
                po_updates[k] = info[k]
        if po_updates:
            for n in po_names:
                frappe.db.set_value("AP Purchase Order", n, po_updates, update_modified=False)

    # Open / in-progress (not yet paid/settled/cancelled) status filter for Bank Verification sync
    unpaid_filter = ["not in", ["Paid", "Paid via Bank Transfer", "Disbursed", "Disbursed via Corporate Bank Transfer", "Settled", "Cancelled"]]

    # 2. Vendor Invoice Claim (Header + Child Items on Drafts & Pending-Approval claims)
    if frappe.db.exists("DocType", "Vendor Invoice Claim"):
        vic_drafts = set(frappe.get_all(
            "Vendor Invoice Claim",
            filters={"docstatus": 0, "status": unpaid_filter},
            pluck="name",
        ))
        if vic_drafts:
            hdr_matches = frappe.get_all(
                "Vendor Invoice Claim",
                filters={"vendor": supplier_id, "name": ["in", list(vic_drafts)]},
                pluck="name",
            )
            hdr_updates = {}
            for k in ("vendor_name", "vendor_gstin", "bank_name", "bank_account_number", "bank_ifsc_code"):
                if info.get(k) and frappe.db.has_column("Vendor Invoice Claim", k):
                    hdr_updates[k] = info[k]
            if hdr_updates:
                for n in hdr_matches:
                    frappe.db.set_value("Vendor Invoice Claim", n, hdr_updates, update_modified=False)

            if frappe.db.exists("DocType", "Vendor Invoice Item"):
                item_rows = frappe.get_all(
                    "Vendor Invoice Item",
                    filters={"vendor": supplier_id, "parent": ["in", list(vic_drafts)]},
                    pluck="name",
                )
                row_updates = {}
                for k in ("vendor_name", "vendor_gstin", "bank_beneficiary_name", "bank_account_number", "bank_ifsc_code", "penny_drop_status"):
                    if info.get(k) and frappe.db.has_column("Vendor Invoice Item", k):
                        row_updates[k] = info[k]
                if row_updates:
                    for rn in item_rows:
                        frappe.db.set_value("Vendor Invoice Item", rn, row_updates, update_modified=False)

    # 3. Admin Weekly Vendor Claim (Child Lines on Drafts & Pending-Approval claims)
    if frappe.db.exists("DocType", "Admin Weekly Vendor Claim") and frappe.db.exists("DocType", "Admin Vendor Claim Item"):
        aw_drafts = frappe.get_all(
            "Admin Weekly Vendor Claim",
            filters={"docstatus": 0, "status": unpaid_filter},
            pluck="name",
        )
        if aw_drafts:
            aw_rows = frappe.get_all(
                "Admin Vendor Claim Item",
                filters={"vendor": supplier_id, "parent": ["in", aw_drafts]},
                pluck="name",
            )
            aw_updates = {}
            for k in ("vendor_name", "bank_beneficiary_name", "bank_account_number", "bank_ifsc_code", "penny_drop_status"):
                if info.get(k) and frappe.db.has_column("Admin Vendor Claim Item", k):
                    aw_updates[k] = info[k]
            if aw_updates:
                for rn in aw_rows:
                    frappe.db.set_value("Admin Vendor Claim Item", rn, aw_updates, update_modified=False)


def on_supplier_update(doc, method=None):
    """Push live Supplier master updates to all open Draft/Returned AP claims & POs."""
    try:
        _push_vendor_and_bank_to_open_drafts(doc.name)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "AP Master Sync: on_supplier_update")


def on_bank_account_update(doc, method=None):
    """Push live Bank Account updates (approval / override / IFSC / account no) to open Draft AP vendor claims."""
    try:
        if getattr(doc, "party_type", None) == "Supplier" and getattr(doc, "party", None):
            _push_vendor_and_bank_to_open_drafts(doc.party)
    except Exception:
        frappe.log_error(frappe.get_traceback(), "AP Master Sync: on_bank_account_update")


# ==============================================================================
# LAYER 3: WHITELISTED LIVE-REFRESH API FOR OPEN BROWSER FORMS (ZERO DATA LOSS)
# ==============================================================================

@frappe.whitelist()
def refresh_live_master_details(doctype: str = "", employee: str = None, custodian: str = None, spoc: str = None, vendor: str = None, vendors=None):
    """
    Returns live master data for an open Draft/Unsaved browser form so users can pull
    updated Employee / Supplier / Bank Account details without reloading or losing unsaved rows.
    """
    result = {"employee": {}, "vendor": {}, "vendors": {}}

    emp_id = employee or custodian
    if not emp_id and spoc:
        emp_id = frappe.db.get_value("Employee", {"user_id": spoc}, "name")
    if emp_id:
        result["employee"] = _get_live_employee_profile(emp_id)

    if vendor:
        result["vendor"] = _get_live_vendor_and_bank(vendor)

    vendor_list = []
    if vendors:
        if isinstance(vendors, str):
            try:
                vendor_list = json.loads(vendors)
            except Exception:
                vendor_list = []
        elif isinstance(vendors, list):
            vendor_list = vendors

    for v in set(vendor_list):
        if v:
            result["vendors"][v] = _get_live_vendor_and_bank(v)

    return result
