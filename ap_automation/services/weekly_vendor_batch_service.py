# Copyright (c) 2026, Quanti and contributors
# For license information, please see license.txt

import datetime
from typing import Any, Dict, List, Optional, Tuple, Union
import frappe
from frappe import _
from frappe.utils import getdate, nowdate, now_datetime, flt, cstr, fmt_money


def get_current_friday(ref_date=None) -> datetime.date:
    """Calculates the Friday date for the current week."""
    dt = getdate(ref_date or nowdate())
    days_ahead = 4 - dt.weekday()
    return dt + datetime.timedelta(days=days_ahead)


@frappe.whitelist()
def preview_approved_vendor_invoices(company: str, cut_off_date: Optional[str] = None) -> Dict[str, Any]:
    """
    Returns the count and total net payable amount of Vendor Invoice Claims
    in 'Approved for Payment' status on or before the cut_off_date.
    Applies active batch collision shielding.
    """
    if not company:
        return {"eligible_count": 0, "total_amount": 0.0, "message": _("Select a Company first.")}

    c_date = getdate(cut_off_date or nowdate())

    # Collision Shield: Exclude claims locked in active unfinalized batches
    active_batch_claims = frappe.db.sql("""
        select distinct it.invoice_claim
        from `tabWeekly Vendor Payment Item` it
        join `tabWeekly Vendor Payment Batch` b on it.parent = b.name
        where b.docstatus < 2
          and b.status not in ('Cancelled', 'Paid')
          and it.status != 'Disputed / Excluded'
          and ifnull(it.invoice_claim, '') != ''
    """, as_dict=True)
    locked_claims = {r["invoice_claim"] for r in active_batch_claims}

    # Query matching Vendor Invoice Claims
    matching_claims = frappe.get_all(
        "Vendor Invoice Claim",
        filters={
            "company": company,
            "status": ["in", ["Pending Accounts Review", "Pending Accounts L2 Approval", "Approved for Payment"]],
            "docstatus": ["<", 2]
        },
        fields=["name", "net_payable_amount", "total_amount", "tax_invoice_date", "creation"]
    )

    eligible_claims = []
    total_amt = 0.0

    for c in matching_claims:
        if c.name in locked_claims:
            continue
        p_date = getdate(c.tax_invoice_date or c.creation or nowdate())
        if p_date <= c_date:
            payable = flt(c.net_payable_amount or c.total_amount or 0.0)
            eligible_claims.append(c.name)
            total_amt += payable

    count = len(eligible_claims)
    return {
        "eligible_count": count,
        "total_amount": round(total_amt, 2),
        "cut_off_date": str(c_date),
        "message": _("{0} approved vendor invoice(s) found totaling INR {1:,.2f} up to cut-off {2}.").format(
            count, total_amt, c_date
        )
    }


@frappe.whitelist()
def fetch_approved_vendor_invoices(
    batch_name: str,
    cut_off_date: Optional[str] = None,
    sync_mode: str = "Safe Append",
    company: Optional[str] = None
) -> Dict[str, Any]:
    """
    Ingests all 'Approved for Payment' Vendor Invoice Claims into the Weekly Vendor Payment Batch.
    Supports Safe Append (preserves already reviewed items) or Fresh Sync.
    Bi-directionally links batch_id on Vendor Invoice Claim.
    """
    if not batch_name or not frappe.db.exists("Weekly Vendor Payment Batch", batch_name):
        frappe.throw(_("Weekly Vendor Payment Batch '{0}' not found.").format(batch_name))

    batch = frappe.get_doc("Weekly Vendor Payment Batch", batch_name)
    if batch.status in ("Paid", "Cancelled"):
        frappe.throw(_("Cannot modify batch '{0}' in '{1}' status.").format(batch.name, batch.status))

    target_company = company or batch.company
    if not target_company:
        frappe.throw(_("Please select a Company Entity on the batch first."))

    c_date = getdate(cut_off_date or batch.batch_date or nowdate())

    # Active Batch Collision Shield (excluding current batch)
    active_batch_claims = frappe.db.sql("""
        select distinct it.invoice_claim
        from `tabWeekly Vendor Payment Item` it
        join `tabWeekly Vendor Payment Batch` b on it.parent = b.name
        where b.docstatus < 2
          and b.name != %s
          and b.status not in ('Cancelled', 'Paid')
          and it.status != 'Disputed / Excluded'
          and ifnull(it.invoice_claim, '') != ''
    """, (batch.name,), as_dict=True)
    locked_claims = {r["invoice_claim"] for r in active_batch_claims}

    # Query approved claims
    candidate_claims = frappe.get_all(
        "Vendor Invoice Claim",
        filters={
            "company": target_company,
            "status": ["in", ["Pending Accounts Review", "Pending Accounts L2 Approval", "Approved for Payment"]],
            "docstatus": ["<", 2]
        },
        fields=[
            "name", "vendor", "vendor_name", "purchase_order", "tax_invoice_number", "tax_invoice_date",
            "bank_name", "bank_account_number", "bank_ifsc_code", "base_amount", "gst_amount",
            "tds_amount", "net_payable_amount", "total_amount", "creation"
        ]
    )

    eligible_claims = []
    for c in candidate_claims:
        if c.name in locked_claims:
            continue
        p_date = getdate(c.tax_invoice_date or c.creation or nowdate())
        if p_date <= c_date:
            eligible_claims.append(c)

    existing_claims = set()
    if sync_mode == "Fresh Sync":
        batch.items = []
    else:
        existing_claims = {it.invoice_claim for it in batch.items if it.invoice_claim}

    existing_item_map = {it.invoice_claim: it for it in batch.items if it.invoice_claim}
    added_count = 0
    for c in eligible_claims:
        net_pay = flt(c.net_payable_amount or c.total_amount or 0.0)
        if c.name in existing_item_map:
            ex = existing_item_map[c.name]
            # Reactivate if previously Disputed/Excluded and now resubmitted back into Accounts stage
            if ex.status == "Disputed / Excluded":
                ex.status = "Pending Payment"
                added_count += 1
            ex.base_amount = flt(c.base_amount)
            ex.gst_amount = flt(c.gst_amount)
            ex.tds_amount = flt(c.tds_amount)
            ex.net_payable_amount = net_pay
            ex.bank_name = c.bank_name or ex.bank_name or ""
            ex.bank_account_number = c.bank_account_number or ex.bank_account_number or ""
            ex.bank_ifsc = c.bank_ifsc_code or ex.bank_ifsc or ""
            frappe.db.set_value("Vendor Invoice Claim", c.name, "batch_id", batch.name, update_modified=False)
            continue

        net_pay = flt(c.net_payable_amount or c.total_amount or 0.0)
        batch.append("items", {
            "invoice_claim": c.name,
            "invoice_number": c.tax_invoice_number or c.name,
            "supplier": c.vendor,
            "supplier_name": c.vendor_name or c.vendor,
            "purchase_order": c.purchase_order or "",
            "invoice_date": c.tax_invoice_date,
            "bank_name": c.bank_name or "",
            "bank_account_number": c.bank_account_number or "",
            "bank_ifsc": c.bank_ifsc_code or "",
            "base_amount": flt(c.base_amount),
            "gst_amount": flt(c.gst_amount),
            "tds_amount": flt(c.tds_amount),
            "net_payable_amount": net_pay,
            "status": "Pending Payment"
        })
        existing_claims.add(c.name)
        added_count += 1

        # Link batch on individual claim
        frappe.db.set_value("Vendor Invoice Claim", c.name, "batch_id", batch.name, update_modified=False)

    # Recalculate batch summary totals
    tot_base = 0.0
    tot_gst = 0.0
    tot_tds = 0.0
    tot_pay = 0.0
    unique_vendors = set()

    for it in batch.items:
        if it.status != "Disputed / Excluded":
            tot_base += flt(it.base_amount)
            tot_gst += flt(it.gst_amount)
            tot_tds += flt(it.tds_amount)
            tot_pay += flt(it.net_payable_amount)
            if it.supplier:
                unique_vendors.add(it.supplier)

    batch.total_invoices_count = sum(1 for it in batch.items if it.status != "Disputed / Excluded")
    batch.total_vendors_count = len(unique_vendors)
    batch.total_base_amount = round(tot_base, 2)
    batch.total_gst_amount = round(tot_gst, 2)
    batch.total_tds_amount = round(tot_tds, 2)
    batch.total_payable_amount = round(tot_pay, 2)

    if batch.status == "Draft":
        batch.status = "Pending Accounts Review"

    batch.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "added_count": added_count,
        "total_invoices_count": batch.total_invoices_count,
        "total_payable_amount": batch.total_payable_amount,
        "cut_off_date": str(c_date),
        "message": _("Fetched {0} new approved vendor invoice(s) (Cut-Off: {1}). Total batch: {2} invoices (INR {3:,.2f}).").format(
            added_count, c_date, batch.total_invoices_count, batch.total_payable_amount
        )
    }


@frappe.whitelist()
def authorize_vendor_batch_by_accounts_director(batch_name: str, remarks: Optional[str] = None) -> Dict[str, Any]:
    """
    Accounts Director Authorization:
    Signs off the Weekly Vendor Payment Batch, transitioning status to 'Approved for Payment'.
    Unlocks IDFC Bank Bulk Excel download and Payment Release handoff.
    """
    if not batch_name or not frappe.db.exists("Weekly Vendor Payment Batch", batch_name):
        frappe.throw(_("Weekly Vendor Payment Batch '{0}' not found.").format(batch_name))

    batch = frappe.get_doc("Weekly Vendor Payment Batch", batch_name)
    user = frappe.session.user

    allowed_roles = {"Accounts Director", "Accounts Manager", "AP Director", "System Manager", "Administrator"}
    user_roles = set(frappe.get_roles(user))
    if not (allowed_roles & user_roles) and user != "Administrator":
        frappe.throw(_("Access Denied: Only Accounts Director or Accounts Manager can authorize vendor payment batches."))

    if not batch.items:
        frappe.throw(_("Cannot authorize an empty vendor payment batch. Please fetch invoices first."))

    batch.status = "Approved for Payment"
    batch.accounts_director = user
    batch.accounts_director_sign_date = now_datetime()
    batch.save(ignore_permissions=True)

    # Cascade 'Approved for Payment' to all active linked Vendor Invoice Claims
    for it in batch.items:
        if it.status != "Disputed / Excluded" and it.invoice_claim and frappe.db.exists("Vendor Invoice Claim", it.invoice_claim):
            frappe.db.set_value(
                "Vendor Invoice Claim",
                it.invoice_claim,
                {
                    "status": "Approved for Payment",
                    "workflow_state": f"Approved in Weekly Batch {batch.name}",
                },
                update_modified=False,
            )

    batch.add_comment(
        "Comment",
        text=f"⭐ <b>Accounts Director Authorization:</b> Authorized by {user} for IDFC Netbanking Payout. Remarks: {remarks or 'Approved for payment.'}"
    )
    frappe.db.commit()

    _notify_vendor_batch_stage(
        batch,
        target_stage="Approved for Payment",
        actor=user,
        remarks=remarks or "Approved for IDFC payment release.",
    )

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "message": _("Batch {0} authorized by Accounts Director! IDFC Disbursal Excel ready for download.").format(batch.name)
    }


@frappe.whitelist()
def trigger_vendor_batch_payment_release_notification(batch_name: str) -> Dict[str, Any]:
    """
    Maker-Checker Handoff:
    Invoked by the Maker (Accounts) after uploading the weekly vendor disbursal file to the IDFC Portal.
    Dynamically resolves the designated AP Director (TO) and Accounts Director (CC) strictly from the AP Approval Matrix,
    stamps immutable audit logs, updates payment release flags, and sends official notification email with direct batch link.
    """
    if not batch_name:
        frappe.throw(_("Batch Name is required."))

    doc = frappe.get_doc("Weekly Vendor Payment Batch", batch_name)
    user = frappe.session.user

    allowed_roles = {
        "Accounts Director", "Accounts L1 Auditor", "Accounts User", "Accounts Manager",
        "Payment Releaser", "AP Director", "System Manager", "Administrator"
    }
    user_roles = set(frappe.get_roles(user))
    if not (allowed_roles & user_roles) and user != "Administrator":
        frappe.throw(_("You do not have permission to trigger payment release notifications."))

    if doc.status not in ("Approved for Payment", "Paid"):
        frappe.throw(_("Batch {0} must be in 'Approved for Payment' status to trigger payment release.").format(batch_name))

    from ap_automation.services.notification_service import notify_payment_releaser_on_idfc_upload

    res = notify_payment_releaser_on_idfc_upload(
        voucher_doctype=doc.doctype,
        voucher_name=doc.name,
        uploaded_by=user
    )

    releaser = res.get("releaser")
    ad = res.get("accounts_director")

    doc.db_set({
        "payment_release_notified": 1,
        "payment_release_notified_on": frappe.utils.now_datetime(),
        "payment_release_maker": user,
        "payment_releaser": releaser if releaser and not doc.payment_releaser else doc.payment_releaser
    }, update_modified=False)

    releaser_display = frappe.db.get_value("User", releaser, "full_name") or releaser
    ad_display = (frappe.db.get_value("User", ad, "full_name") or ad) if ad else "N/A"
    doc.add_comment(
        "Comment",
        text=f"📤 <b>Payment Release Notified:</b> IDFC Excel disbursal file uploaded to IDFC Netbanking by {user}. "
             f"Payout authorization request dispatched to AP Director (<b>{releaser_display}</b>) with CC to Accounts Director (<b>{ad_display}</b>)."
    )
    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "batch_name": doc.name,
        "releaser": releaser,
        "accounts_director": ad,
        "message": _("Payment Release notification sent! AP Director ({0}) has been notified.").format(releaser_display)
    }


@frappe.whitelist()
def disburse_weekly_vendor_batch(batch_name: str, payment_reference: str, remarks: Optional[str] = None) -> Dict[str, Any]:
    """
    Bank Settlement & Stamping (Payment Releaser / AP Director):
    Marks the batch as 'Paid', stamps Bank Batch UTR reference, and automatically
    updates all linked Vendor Invoice Claims to 'Paid' with audit trail logging.
    """
    if not batch_name or not frappe.db.exists("Weekly Vendor Payment Batch", batch_name):
        frappe.throw(_("Weekly Vendor Payment Batch '{0}' not found.").format(batch_name))

    if not payment_reference or not str(payment_reference).strip():
        frappe.throw(_("Bank Disbursal / UTR Reference is required."), title=_("UTR Mandatory"))

    batch = frappe.get_doc("Weekly Vendor Payment Batch", batch_name)
    user = frappe.session.user

    allowed_roles = {"Payment Releaser", "AP Director", "Accounts Director", "Accounts Manager", "System Manager", "Administrator"}
    user_roles = set(frappe.get_roles(user))
    if not (allowed_roles & user_roles) and user != "Administrator":
        frappe.throw(_("Unauthorized: Only Payment Releaser or AP Director can disburse vendor batches."))

    if batch.status != "Approved for Payment":
        frappe.throw(_("Batch '{0}' must be in 'Approved for Payment' to disburse.").format(batch.name))

    clean_utr = str(payment_reference).strip().upper()
    now_ts = now_datetime()

    batch.status = "Paid"
    batch.payment_reference = clean_utr
    batch.payment_date = now_ts
    if not batch.payment_releaser:
        batch.payment_releaser = user

    settled_count = 0
    for it in batch.items:
        if it.status != "Disputed / Excluded":
            it.status = "Paid"
            it.utr_reference = clean_utr

            # Cascade status to individual Vendor Invoice Claim
            if it.invoice_claim and frappe.db.exists("Vendor Invoice Claim", it.invoice_claim):
                claim_updates = {
                    "status": "Paid",
                    "workflow_state": "Disbursed via Corporate Bank Transfer"
                }
                for col in ("utr_reference", "payment_reference", "utr"):
                    if frappe.db.has_column("Vendor Invoice Claim", col):
                        claim_updates[col] = clean_utr
                frappe.db.set_value("Vendor Invoice Claim", it.invoice_claim, claim_updates, update_modified=False)

                # Record in AP Approval Trail
                trail_entry = frappe.get_doc({
                    "doctype": "AP Approval Trail",
                    "parent": it.invoice_claim,
                    "parenttype": "Vendor Invoice Claim",
                    "parentfield": "approval_trail",
                    "level_number": 6,
                    "level_name": "Stage 6: Bank Disbursement & UTR Stamped (Weekly Batch)",
                    "action_taken_by": user,
                    "action": "APPROVED",
                    "action_timestamp": now_ts,
                    "remarks": f"Disbursed via Weekly Vendor Batch #{batch.name} | Bank UTR: {clean_utr} | {remarks or 'Settled'}"
                })
                trail_entry.insert(ignore_permissions=True)

                settled_count += 1

    batch.save(ignore_permissions=True)
    batch.add_comment(
        "Comment",
        text=f"💳 <b>Payment Disbursed:</b> Bank Batch UTR <code>{clean_utr}</code> stamped by {user}. {settled_count} vendor invoice(s) marked Paid."
    )
    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "settled_count": settled_count,
        "utr": clean_utr,
        "message": _("Batch {0} disbursed! {1} vendor invoice(s) marked Paid with UTR {2}.").format(batch.name, settled_count, clean_utr)
    }


def _resolve_vendor_batch_recipients(company: str, level_keyword: str, fallback_roles: List[str]) -> List[str]:
    """Resolves email recipients from AP Approval Matrix for AP Vendor Invoice, falling back to active role holders."""
    recipients = []
    try:
        matrices = frappe.get_all(
            "AP Approval Matrix",
            filters={"company": company, "document_lane": "AP Vendor Invoice", "is_active": 1},
            pluck="name",
        )
        for m_name in matrices:
            levels = frappe.get_all(
                "AP Approval Level",
                filters={"parent": m_name},
                fields=["level_name", "designated_approver"],
                order_by="level_number asc",
            )
            for lv in levels:
                if level_keyword.lower() in (lv.level_name or "").lower() and lv.designated_approver:
                    if lv.designated_approver not in recipients:
                        recipients.append(lv.designated_approver)
    except Exception:
        pass

    if not recipients:
        role_users = frappe.get_all(
            "Has Role",
            filters={"role": ["in", fallback_roles], "parenttype": "User"},
            pluck="parent",
        )
        for u in set(role_users):
            if u not in ("Administrator", "Guest") and frappe.db.get_value("User", u, "enabled"):
                recipients.append(u)
    return recipients


def _notify_vendor_batch_stage(batch, target_stage: str, actor: str, remarks: str = "", extra_recipients: Optional[List[str]] = None):
    """Dispatches clean workflow notification emails for Weekly Vendor Payment Batch transitions."""
    try:
        if extra_recipients:
            to_list = [r for r in extra_recipients if r and r not in ("Administrator", "Guest")]
        elif target_stage == "Pending Accounts Director":
            to_list = _resolve_vendor_batch_recipients(batch.company, "Accounts L2", ["Accounts Director", "AP Director"])
        elif target_stage == "Pending Accounts Review":
            to_list = _resolve_vendor_batch_recipients(batch.company, "Accounts L1", ["Accounts L1 Auditor", "Accounts Manager"])
        else:
            to_list = _resolve_vendor_batch_recipients(batch.company, "Payment Release", ["Payment Releaser", "Accounts L1 Auditor"])

        if not to_list:
            return

        doc_url = frappe.utils.get_url_to_form("Weekly Vendor Payment Batch", batch.name)
        subject = f"[AP Vendor Batch] {batch.name} ({batch.company}) — {target_stage}"
        body = f"""
            <p>Dear Team,</p>
            <p>Weekly Vendor Payment Batch <b>{batch.name}</b> for <b>{batch.company}</b> has moved to <b>{target_stage}</b>.</p>
            <ul>
                <li><b>Action By:</b> {actor}</li>
                <li><b>Active Invoices:</b> {batch.total_invoices_count}</li>
                <li><b>Total Net Payout:</b> INR {flt(batch.total_payable_amount):,.2f}</li>
                <li><b>Remarks:</b> {frappe.utils.escape_html(remarks or 'N/A')}</li>
            </ul>
            <p><a href="{doc_url}" style="display:inline-block;padding:8px 16px;background:#2563eb;color:#fff;text-decoration:none;border-radius:6px;font-weight:700;">Open Weekly Vendor Batch</a></p>
        """
        frappe.sendmail(
            recipients=to_list,
            subject=subject,
            message=body,
            reference_doctype="Weekly Vendor Payment Batch",
            reference_name=batch.name,
        )
    except Exception as e:
        frappe.log_error(f"Weekly Vendor Batch email notification warning ({batch.name}): {e}", "Vendor Batch Email")


def _recalculate_vendor_batch_totals(batch):
    tot_base = tot_gst = tot_tds = tot_pay = 0.0
    unique_vendors = set()
    active_count = 0
    for it in (batch.items or []):
        if it.status != "Disputed / Excluded":
            active_count += 1
            tot_base += flt(it.base_amount)
            tot_gst += flt(it.gst_amount)
            tot_tds += flt(it.tds_amount)
            tot_pay += flt(it.net_payable_amount)
            if it.supplier:
                unique_vendors.add(it.supplier)
    batch.total_invoices_count = active_count
    batch.total_vendors_count = len(unique_vendors)
    batch.total_base_amount = round(tot_base, 2)
    batch.total_gst_amount = round(tot_gst, 2)
    batch.total_tds_amount = round(tot_tds, 2)
    batch.total_payable_amount = round(tot_pay, 2)


@frappe.whitelist()
def approve_vendor_batch_by_accounts_l1(batch_name: str, remarks: Optional[str] = None) -> Dict[str, Any]:
    """
    Accounts L1 Audit Clearance on Weekly Vendor Payment Batch:
    Advances batch from 'Pending Accounts Review' -> 'Pending Accounts Director'
    and advances all active linked Vendor Invoice Claims -> 'Pending Accounts L2 Approval'.
    """
    if not batch_name or not frappe.db.exists("Weekly Vendor Payment Batch", batch_name):
        frappe.throw(_("Weekly Vendor Payment Batch '{0}' not found.").format(batch_name))

    user = frappe.session.user
    allowed = {"Accounts L1 Auditor", "Accounts User", "Accounts Manager", "Accounts Director", "AP Director", "System Manager", "Administrator"}
    if user != "Administrator" and not (allowed & set(frappe.get_roles(user))):
        frappe.throw(_("Access Denied: Only Accounts L1 / Accounts Team can clear Accounts L1 audit."))

    batch = frappe.get_doc("Weekly Vendor Payment Batch", batch_name)
    _recalculate_vendor_batch_totals(batch)
    if batch.total_invoices_count <= 0:
        frappe.throw(_("Cannot clear an empty vendor batch. Please fetch invoices first."))

    batch.status = "Pending Accounts Director"
    batch.save(ignore_permissions=True)

    for it in batch.items:
        if it.status != "Disputed / Excluded" and it.invoice_claim and frappe.db.exists("Vendor Invoice Claim", it.invoice_claim):
            cur_st = frappe.db.get_value("Vendor Invoice Claim", it.invoice_claim, "status")
            if cur_st == "Pending Accounts Review":
                frappe.db.set_value(
                    "Vendor Invoice Claim",
                    it.invoice_claim,
                    {
                        "status": "Pending Accounts L2 Approval",
                        "workflow_state": f"Accounts L1 Cleared in Batch {batch.name}",
                    },
                    update_modified=False,
                )

    batch.add_comment(
        "Comment",
        text=f"✅ <b>Accounts L1 Audit Cleared:</b> Audited by {user} ({batch.total_invoices_count} invoices, INR {flt(batch.total_payable_amount):,.2f}) and forwarded to Accounts Director. Remarks: {remarks or 'Verified.'}",
    )
    frappe.db.commit()

    _notify_vendor_batch_stage(
        batch,
        target_stage="Pending Accounts Director",
        actor=user,
        remarks=remarks or "Accounts L1 audit complete. Ready for Accounts Director sanction.",
    )

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "new_status": batch.status,
        "message": _("Accounts L1 audit cleared! Batch {0} forwarded to Accounts Director.").format(batch.name),
    }


@frappe.whitelist()
def return_vendor_batch_to_accounts_l1(batch_name: str, remarks: str) -> Dict[str, Any]:
    """
    Accounts Director Whole-Batch Return to Accounts L1:
    Moves batch from 'Pending Accounts Director' -> 'Pending Accounts Review' with mandatory remarks.
    """
    if not remarks or len(remarks.strip()) < 10:
        frappe.throw(_("Detailed return remarks (minimum 10 characters) are mandatory."))

    user = frappe.session.user
    allowed = {"Accounts Director", "AP Director", "Accounts Manager", "System Manager", "Administrator"}
    if user != "Administrator" and not (allowed & set(frappe.get_roles(user))):
        frappe.throw(_("Access Denied: Only Accounts Director can return the batch to Accounts L1."))

    batch = frappe.get_doc("Weekly Vendor Payment Batch", batch_name)
    batch.status = "Pending Accounts Review"
    batch.save(ignore_permissions=True)

    for it in batch.items:
        if it.status != "Disputed / Excluded" and it.invoice_claim and frappe.db.exists("Vendor Invoice Claim", it.invoice_claim):
            cur_st = frappe.db.get_value("Vendor Invoice Claim", it.invoice_claim, "status")
            if cur_st == "Pending Accounts L2 Approval":
                frappe.db.set_value(
                    "Vendor Invoice Claim",
                    it.invoice_claim,
                    {
                        "status": "Pending Accounts Review",
                        "workflow_state": f"Returned to Accounts L1 from Batch {batch.name}",
                    },
                    update_modified=False,
                )

    batch.add_comment(
        "Comment",
        text=f"↩️ <b>Returned to Accounts L1 by {user}:</b> {frappe.utils.escape_html(remarks.strip())}",
    )
    frappe.db.commit()

    _notify_vendor_batch_stage(
        batch,
        target_stage="Pending Accounts Review",
        actor=user,
        remarks=remarks.strip(),
    )

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "new_status": batch.status,
        "message": _("Batch {0} returned to Accounts L1 for review.").format(batch.name),
    }


@frappe.whitelist()
def send_back_vendor_batch_item(
    batch_name: str,
    invoice_claim: str,
    return_to: str,
    reason: str,
) -> Dict[str, Any]:
    """
    Per-Invoice Send-Back inside Weekly Vendor Payment Batch:
    - return_to == 'Employee': excludes the invoice from the batch (rest of batch proceeds!),
      sets Vendor Invoice Claim -> 'Disputed' with Fast-Tracker origin stage & baseline amount,
      and emails the Employee/Submitter directly.
    - return_to == 'Accounts L1': returns that invoice to 'Pending Accounts Review' with Fast-Tracker
      origin 'Pending Accounts L2 Approval' and emails Accounts L1 directly.
    """
    if not reason or len(reason.strip()) < 10:
        frappe.throw(_("Please provide a detailed return reason (minimum 10 characters)."))

    user = frappe.session.user
    allowed = {"Accounts L1 Auditor", "Accounts User", "Accounts Manager", "Accounts Director", "AP Director", "System Manager", "Administrator"}
    if user != "Administrator" and not (allowed & set(frappe.get_roles(user))):
        frappe.throw(_("Access Denied: Only Accounts L1 or Accounts Director can return batch invoices."))

    batch = frappe.get_doc("Weekly Vendor Payment Batch", batch_name)
    target_row = next((r for r in batch.items if r.invoice_claim == invoice_claim), None)
    if not target_row:
        frappe.throw(_("Invoice '{0}' not found in batch '{1}'.").format(invoice_claim, batch_name))

    origin_stage = "Pending Accounts L2 Approval" if batch.status == "Pending Accounts Director" else "Pending Accounts Review"
    rt = (return_to or "Employee").strip()

    claim = frappe.get_doc("Vendor Invoice Claim", invoice_claim)
    baseline_amt = flt(claim.net_payable_amount or claim.total_amount or 0.0)

    if rt == "Accounts L1":
        frappe.db.set_value(
            "Vendor Invoice Claim",
            invoice_claim,
            {
                "status": "Pending Accounts Review",
                "workflow_state": f"Returned to Accounts L1 by {user}",
                "return_origin_stage": origin_stage,
                "returned_by": user,
                "return_baseline_amount": baseline_amt,
            },
            update_modified=True,
        )
        claim.add_comment("Comment", f"↩️ <b>Returned to Accounts L1 from Batch {batch.name} by {user}:</b> {frappe.utils.escape_html(reason.strip())}")
        batch.add_comment("Comment", f"↩️ <b>Invoice {invoice_claim} returned to Accounts L1 by {user}:</b> {frappe.utils.escape_html(reason.strip())}")
        frappe.db.commit()

        l1_emails = _resolve_vendor_batch_recipients(batch.company, "Accounts L1", ["Accounts L1 Auditor", "Accounts Manager"])
        if l1_emails:
            claim_url = frappe.utils.get_url_to_form("Vendor Invoice Claim", invoice_claim)
            frappe.sendmail(
                recipients=l1_emails,
                subject=f"[Action Required] Vendor Invoice {invoice_claim} Returned to Accounts L1",
                message=f"<p>Vendor Invoice <b>{invoice_claim}</b> (Batch <b>{batch.name}</b>) was returned to Accounts L1 by <b>{user}</b>.</p><p><b>Reason:</b> {frappe.utils.escape_html(reason.strip())}</p><p><a href='{claim_url}'>Open Vendor Invoice Claim</a></p>",
                reference_doctype="Vendor Invoice Claim",
                reference_name=invoice_claim,
            )
        return {
            "status": "SUCCESS",
            "invoice_claim": invoice_claim,
            "return_to": "Accounts L1",
            "batch_payable": batch.total_payable_amount,
            "message": _("Invoice {0} returned to Accounts L1.").format(invoice_claim),
        }

    # Default: Return to Employee / Submitter (exclude from batch so remaining invoices proceed smoothly)
    target_row.status = "Disputed / Excluded"
    _recalculate_vendor_batch_totals(batch)
    batch.save(ignore_permissions=True)

    frappe.db.set_value(
        "Vendor Invoice Claim",
        invoice_claim,
        {
            "status": "Disputed",
            "batch_id": "",
            "workflow_state": f"Returned to Submitter by {user}",
            "return_origin_stage": origin_stage,
            "returned_by": user,
            "return_baseline_amount": baseline_amt,
        },
        update_modified=True,
    )
    claim.add_comment(
        "Comment",
        f"🚫 <b>Returned for Correction from Batch {batch.name} by {user}:</b> {frappe.utils.escape_html(reason.strip())} (Fast-Tracker active -> returns directly to {origin_stage} once corrected).",
    )
    batch.add_comment(
        "Comment",
        f"↩️ <b>Invoice {invoice_claim} Excluded & Returned to Employee ({claim.owner}) by {user}:</b> {frappe.utils.escape_html(reason.strip())}",
    )
    frappe.db.commit()

    # Notify Employee / Submitter directly
    if claim.owner and claim.owner not in ("Administrator", "Guest"):
        claim_url = frappe.utils.get_url_to_form("Vendor Invoice Claim", invoice_claim)
        frappe.sendmail(
            recipients=[claim.owner],
            subject=f"[Correction Required] Vendor Invoice {invoice_claim} Returned by {user}",
            message=(
                f"<p>Dear {frappe.utils.escape_html(frappe.db.get_value('User', claim.owner, 'full_name') or claim.owner)},</p>"
                f"<p>Your Vendor Invoice Claim <b>{invoice_claim}</b> ({claim.vendor_name or ''}, INR {baseline_amt:,.2f}) was returned for correction by <b>{user}</b>.</p>"
                f"<p><b>Reason:</b> {frappe.utils.escape_html(reason.strip())}</p>"
                f"<p><b>⚡ Fast-Tracker Active:</b> Once corrected (if Net Payable &le; INR {baseline_amt:,.2f}), click <b>Fast-Track Resubmit</b> to send it directly back to <b>{origin_stage}</b> without repeating Manager &amp; Director approvals.</p>"
                f"<p><a href='{claim_url}' style='display:inline-block;padding:8px 16px;background:#2563eb;color:#fff;text-decoration:none;border-radius:6px;font-weight:700;'>Fix &amp; Fast-Track Resubmit</a></p>"
            ),
            reference_doctype="Vendor Invoice Claim",
            reference_name=invoice_claim,
        )

    return {
        "status": "SUCCESS",
        "invoice_claim": invoice_claim,
        "return_to": "Employee",
        "origin_stage": origin_stage,
        "batch_payable": batch.total_payable_amount,
        "message": _("Invoice {0} excluded from batch and returned to Submitter ({1}). Remaining batch total: INR {2:,.2f}.").format(
            invoice_claim, claim.owner, batch.total_payable_amount
        ),
    }


@frappe.whitelist()
def add_selected_claims_to_weekly_vendor_batch(docnames: Any) -> Dict[str, Any]:
    """
    Groups selected Vendor Invoice Claims by Company and adds them into each Company's
    open Weekly Vendor Payment Batch (creating one if needed) for centralized IDFC Excel
    & Bills/Bank Proofs ZIP storage and disbursal.
    """
    import json as _json
    names = _json.loads(docnames) if isinstance(docnames, str) else (docnames or [])
    if not isinstance(names, list) or not names:
        frappe.throw("Please select at least one Vendor Invoice Claim.")

    eligible_statuses = {
        "Pending Accounts Review",
        "Pending Accounts L2 Approval",
        "Approved for Payment",
        "Queued for Payment Release",
    }
    by_company = {}
    skipped = []

    for name in names:
        if not frappe.db.exists("Vendor Invoice Claim", name):
            skipped.append({"name": name, "reason": "Not found"})
            continue
        claim = frappe.get_doc("Vendor Invoice Claim", name)
        if claim.status not in eligible_statuses:
            skipped.append({"name": name, "reason": f"Status '{claim.status}' is not eligible for Weekly Vendor Batch"})
            continue
        existing_batch = getattr(claim, "batch_id", None)
        if existing_batch and frappe.db.exists("Weekly Vendor Payment Batch", existing_batch):
            b_st = frappe.db.get_value("Weekly Vendor Payment Batch", existing_batch, "status")
            if b_st not in ("Cancelled", "Rejected"):
                skipped.append({"name": name, "reason": f"Already linked to Batch {existing_batch}"})
                continue
        co = claim.company or frappe.defaults.get_user_default("Company")
        by_company.setdefault(co, []).append(claim)

    batches_info = []
    friday_dt = get_current_friday()

    for company, claims in by_company.items():
        # Reuse existing open batch for this company if present
        existing_name = frappe.db.get_value(
            "Weekly Vendor Payment Batch",
            {"company": company, "status": ["in", ["Draft", "Pending Accounts Review", "Pending Accounts Director"]]},
            "name",
            order_by="creation desc",
        )
        if existing_name:
            batch = frappe.get_doc("Weekly Vendor Payment Batch", existing_name)
        else:
            batch = frappe.new_doc("Weekly Vendor Payment Batch")
            batch.company = company
            batch.batch_date = friday_dt
            batch.status = "Pending Accounts Director" if all(c.status == "Approved for Payment" for c in claims) else "Pending Accounts Review"

        existing_ids = {it.invoice_claim for it in (batch.items or [])}
        added_here = 0
        for c in claims:
            if c.name in existing_ids:
                continue
            # Resolve vendor & bank from first non-disputed row or parent
            first_row = next((r for r in (c.items or []) if getattr(r, "line_status", "") != "Disputed / Discrepancy"), None)
            supp = (first_row.vendor if first_row else None) or c.vendor or ""
            supp_name = (first_row.vendor_name if first_row else None) or c.vendor_name or supp
            b_ac = (first_row.bank_account_number if first_row else None) or c.bank_account_number or ""
            b_ifsc = (first_row.bank_ifsc_code if first_row else None) or c.bank_ifsc_code or ""
            inv_no = c.tax_invoice_number or (first_row.invoice_number if first_row else "") or ""

            batch.append("items", {
                "invoice_claim": c.name,
                "supplier": supp,
                "supplier_name": supp_name,
                "invoice_number": inv_no,
                "net_payable_amount": flt(c.net_payable_amount or 0.0),
                "bank_account_number": b_ac,
                "bank_ifsc": b_ifsc,
                "status": "Pending Payment",
                "base_amount": flt(c.base_amount or 0.0),
                "gst_amount": flt(c.gst_amount or 0.0),
                "tds_amount": flt(c.tds_amount or 0.0),
            })
            added_here += 1

        _recalculate_vendor_batch_totals(batch)
        batch.flags.ignore_validate = True
        if batch.is_new():
            batch.insert(ignore_permissions=True)
        else:
            batch.save(ignore_permissions=True)

        for c in claims:
            frappe.db.set_value("Vendor Invoice Claim", c.name, "batch_id", batch.name, update_modified=False)

        batches_info.append({"batch_name": batch.name, "company": company, "added": added_here})

    return {
        "status": "SUCCESS",
        "batches": batches_info,
        "skipped": skipped,
    }


@frappe.whitelist()
def download_weekly_vendor_batch_proofs_zip(batch_name: str):
    """
    Bundles all Vendor Bills and Vendor Bank Proofs for every non-disputed claim in a
    Weekly Vendor Payment Batch into a clean 2-folder ZIP (Bills/ and Bank_Details/)
    and logs the download in the Batch timeline.
    """
    import io
    import os
    import zipfile
    from frappe.utils.file_manager import get_file_path

    if not batch_name or not frappe.db.exists("Weekly Vendor Payment Batch", batch_name):
        frappe.throw(f"Weekly Vendor Payment Batch '{batch_name}' not found.")

    batch = frappe.get_doc("Weekly Vendor Payment Batch", batch_name)
    active_claims = [it.invoice_claim for it in (batch.items or []) if it.status != "Disputed / Excluded" and it.invoice_claim]
    if not active_claims:
        frappe.throw("No active vendor invoice claims found in this batch.")

    buf = io.BytesIO()
    added_files = 0
    seen_bank_files = set()

    def _safe_name(val: str) -> str:
        return "".join(ch if (ch.isalnum() or ch in ("-", "_", ".")) else "_" for ch in str(val or "").strip())[:70]

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for cname in active_claims:
            if not frappe.db.exists("Vendor Invoice Claim", cname):
                continue
            cdoc = frappe.get_doc("Vendor Invoice Claim", cname)
            rows = cdoc.items or []
            for idx, r in enumerate(rows, start=1):
                if getattr(r, "line_status", "") == "Disputed / Discrepancy":
                    continue
                bill_url = getattr(r, "receipt_attachment", None) or getattr(cdoc, "tax_invoice_attachment", None)
                if bill_url:
                    try:
                        fpath = get_file_path(bill_url)
                        if fpath and os.path.exists(fpath):
                            ext = os.path.splitext(fpath)[1] or ".pdf"
                            arc = f"Bills/{_safe_name(cname)}_R{idx}_{_safe_name(r.vendor_name or r.vendor)}_{_safe_name(r.invoice_number)}{ext}"
                            zf.write(fpath, arc)
                            added_files += 1
                    except Exception:
                        pass

                bank_url = getattr(r, "bank_proof_attachment", None) or getattr(cdoc, "bank_proof_attachment", None)
                vkey = (r.vendor or cdoc.vendor or "").strip()
                if bank_url and (vkey, bank_url) not in seen_bank_files:
                    seen_bank_files.add((vkey, bank_url))
                    try:
                        fpath = get_file_path(bank_url)
                        if fpath and os.path.exists(fpath):
                            ext = os.path.splitext(fpath)[1] or ".pdf"
                            arc = f"Bank_Details/{_safe_name(r.vendor_name or vkey)}_BankProof{ext}"
                            zf.write(fpath, arc)
                            added_files += 1
                    except Exception:
                        pass

    if added_files == 0:
        frappe.throw("No bill or bank proof files were found on disk for the claims in this batch.")

    buf.seek(0)
    zip_bytes = buf.getvalue()
    filename = f"{batch_name}_Bills_and_Bank_Proofs.zip"

    try:
        batch.add_comment("Comment", f"📦 <b>Bills & Bank Proofs ZIP downloaded</b> by {frappe.session.user} ({added_files} files across {len(active_claims)} claims).")
    except Exception:
        pass

    frappe.local.response.filename = filename
    frappe.local.response.filecontent = zip_bytes
    frappe.local.response.type = "download"
