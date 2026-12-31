# -*- coding: utf-8 -*-
# Copyright (c) 2026, Quanti and contributors
# For license information, please see license.txt

"""
Enterprise Weekly Accounts Audit Batch (WAAB) Service
Consolidates all Admin L2 approved claims into a single Weekly Friday Batch for Accounts L1 & Accounts Director.
Includes row-level locking, broad status matching, dispute isolation, and full audit tracking.
"""

from typing import Any, Dict, List, Optional, Tuple, Union
import frappe
from frappe import _
from frappe.utils import getdate, nowdate, now_datetime, flt, cstr, fmt_money
import datetime
from ap_automation.services import employee_reimbursement_notification_service as notif


def get_current_friday(ref_date=None) -> datetime.date:
    """Calculates the Friday date for the current week."""
    dt = getdate(ref_date or nowdate())
    # Monday is 0, Friday is 4, Sunday is 6
    days_ahead = 4 - dt.weekday()
    return dt + datetime.timedelta(days=days_ahead)


@frappe.whitelist()
def generate_weekly_accounts_batch(company: str, batch_date: Optional[str] = None) -> Dict[str, Any]:
    """
    Consolidates all Admin L2 approved claims for a company into a single Weekly Accounts Audit Batch.
    Supports broad status matching across all workflow variations.
    """
    if not company:
        frappe.throw("Company Entity is required to generate a Weekly Accounts Audit Batch.")

    friday_date = get_current_friday(batch_date)
    week_str = friday_date.strftime("%Y-W%W")

    # Fetch all claims awaiting Accounts Audit (cleared by Admin L2)
    claims = frappe.db.sql("""
        SELECT name, employee, employee_name, department, claim_category,
               posting_date, total_claim_amount, sanctioned_amount,
               bank_name, bank_account_number, bank_ifsc_code AS bank_ifsc
        FROM `tabEmployee Reimbursement Claim`
        WHERE company = %s
          AND status IN (
              'Pending Accounts L1',
              'Pending Accounts L1 Review',
              'Pending Accounts L1 Audit',
              'Admin L2 Approved',
              'Queued in Accounts Batch',
              'Friday Accounts Queue',
              'Queued in Batch',
              'Pending Weekly Accounts Batch'
          )
        ORDER BY employee_name ASC, posting_date ASC
    """, (company,), as_dict=True)

    if not claims:
        return {
            "status": "NO_CLAIMS",
            "message": f"No claims currently pending Accounts Audit for {company} on Friday {friday_date}."
        }

    # Check if a batch already exists for this Friday in Draft/Pending status
    existing_batch_name = frappe.db.get_value(
        "Weekly Accounts Audit Batch",
        {"company": company, "batch_date": friday_date, "status": ["in", ["Draft", "Pending Accounts L1 Audit"]]},
        "name"
    )

    if existing_batch_name:
        batch = frappe.get_doc("Weekly Accounts Audit Batch", existing_batch_name)
        batch.items = []  # Refresh items
    else:
        batch = frappe.new_doc("Weekly Accounts Audit Batch")
        batch.company = company
        batch.batch_date = friday_date
        batch.week_number = week_str
        batch.status = "Pending Accounts L1 Audit"

    total_claimed = 0.0
    total_sanctioned = 0.0
    unique_employees = set()

    for c in claims:
        claimed = flt(c.total_claim_amount)
        sanctioned = flt(c.sanctioned_amount or c.total_claim_amount)
        total_claimed += claimed
        total_sanctioned += sanctioned
        unique_employees.add(c.employee)

        # Count receipts attached
        receipt_count = frappe.db.count("File", {
            "attached_to_doctype": "Employee Reimbursement Claim",
            "attached_to_name": c.name
        }) or 1

        # Determine primary Expense Head from claim lines (leave empty for Accounts L1 audit if unclassified)
        valid_accounting_heads = {
            "STAFF WELFARE", "FOOD EXPENSES", "HOTEL EXPENSES", "OFFICE EXPENSES", "OFFICE EXPENSES - GROCERY",
            "OFFICE EXPENSES - POOJA", "PRINTING & STATIONARY", "COURIER CHARGES",
            "POWER & FUEL EXPENSES", "TRAVEL EXPENSES", "OTHER EXPENSES", "OTHER / VENDOR LEDGER"
        }
        line_heads = frappe.db.sql("""
            SELECT DISTINCT expense_head
            FROM `tabEmployee Reimbursement Line`
            WHERE parent = %s AND expense_head IS NOT NULL AND expense_head != ''
            ORDER BY idx ASC
        """, (c.name,), pluck=True)
        distinct_valid_heads = []
        for lh in (line_heads or []):
            lh_up = str(lh).strip().upper()
            if lh_up in valid_accounting_heads and lh_up not in distinct_valid_heads:
                distinct_valid_heads.append(lh_up)
        primary_head = " + ".join(distinct_valid_heads) if distinct_valid_heads else ""

        batch.append("items", {
            "voucher_type": "Employee Reimbursement Claim",
            "voucher_no": c.name,
            "employee_id": c.employee,
            "employee_name": c.employee_name,
            "department": c.department or "General",
            "bank_name": c.bank_name or "Salary Bank",
            "bank_account_number": c.bank_account_number or "",
            "bank_ifsc": c.bank_ifsc or "",
            "claim_category": c.claim_category or "General Expense",
            "expense_head": primary_head,
            "claim_date": c.posting_date,
            "claimed_amount": claimed,
            "sanctioned_amount": sanctioned,
            "status": "Pending Audit",
            "receipt_count": receipt_count,
            "jv_number": getattr(c, "jv_number", None) or "",
            "jv_date": getattr(c, "jv_date", None)
        })

    batch.total_claims_count = len(claims)
    batch.total_employees_count = len(unique_employees)
    batch.total_claimed_amount = round(total_claimed, 2)
    batch.total_sanctioned_amount = round(total_sanctioned, 2)
    batch.total_disputed_amount = 0.0

    batch.save(ignore_permissions=True)
    frappe.db.commit()

    # Dispatch Single Consolidated Email to Accounts L1
    try:
        notif.notify_accounts_l1_on_weekly_batch_ready(batch.name)
    except Exception as e:
        frappe.log_error(f"Failed to send weekly batch notification for {batch.name}: {str(e)}", "AP Batch Error")

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "claims_count": len(claims),
        "employees_count": len(unique_employees),
        "total_amount": round(total_claimed, 2),
        "message": f"Weekly Accounts Batch {batch.name} compiled with {len(claims)} claims for ₹ {total_claimed:,.2f}."
    }


@frappe.whitelist()
def generate_all_weekly_accounts_batches() -> Dict[str, Any]:
    """
    Cron Entrypoint: Scheduled every Friday at 12:00 PM.
    Generates weekly audit batches for all active companies.
    """
    companies = frappe.get_all("Company", pluck="name")
    results = {}
    for comp in companies:
        try:
            res = generate_weekly_accounts_batch(comp)
            results[comp] = res
        except Exception as e:
            results[comp] = {"status": "ERROR", "message": str(e)}
            frappe.log_error(f"Error generating Friday batch for {comp}: {str(e)}", "AP Friday Cron Error")
    return results


@frappe.whitelist()
def dispute_batch_item(batch_name: str, voucher_no: str, dispute_reason: str) -> Dict[str, Any]:
    """
    Accounts disputes a specific voucher in the batch:
    - Detaches the voucher from the batch and returns it directly to the Employee.
    - Other vouchers in the batch remain untouched and move forward.
    """
    if not batch_name or not voucher_no or not dispute_reason:
        frappe.throw("Batch Name, Voucher Number, and Dispute Reason are mandatory.")

    # Concurrency Lock
    frappe.db.sql("SELECT name FROM `tabWeekly Accounts Audit Batch` WHERE name = %s FOR UPDATE", (batch_name,))

    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)
    found_item = None
    for it in batch.items:
        if it.voucher_no == voucher_no:
            found_item = it
            break

    if not found_item:
        frappe.throw(f"Voucher #{voucher_no} not found in Batch {batch_name}.")

    found_item.status = "Disputed / Returned"
    found_item.dispute_reason = dispute_reason.strip()

    # Recalculate batch totals
    sanctioned_total = 0.0
    disputed_total = 0.0
    for it in batch.items:
        if it.status == "Disputed / Returned":
            disputed_total += flt(it.claimed_amount)
        else:
            sanctioned_total += flt(it.sanctioned_amount or it.claimed_amount)

    batch.total_sanctioned_amount = round(sanctioned_total, 2)
    batch.total_disputed_amount = round(disputed_total, 2)
    batch.save(ignore_permissions=True)

    # Return the individual claim back to Employee with dispute reason
    from ap_automation.services import employee_expense_approval_service
    employee_expense_approval_service.reject_claim_flexible(
        voucher_name=voucher_no,
        reason=dispute_reason,
        return_to="Employee"
    )

    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "voucher_no": voucher_no,
        "message": f"Voucher #{voucher_no} returned to employee with dispute reason. Remaining batch total: INR {batch.total_sanctioned_amount:,.2f}."
    }


@frappe.whitelist()
def audit_and_sanction_weekly_batch(batch_name: str, remarks: Optional[str] = None) -> Dict[str, Any]:
    """
    Stage: Accounts L1 Auditor audits and sanctions the weekly batch -> Passes to Accounts Director.
    Includes row-level lock against concurrent modifications.
    """
    user = frappe.session.user

    # Concurrency Lock
    frappe.db.sql("SELECT name FROM `tabWeekly Accounts Audit Batch` WHERE name = %s FOR UPDATE", (batch_name,))

    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)

    if batch.status not in ("Draft", "Pending Accounts L1 Audit"):
        frappe.throw(f"Batch {batch_name} is in status '{batch.status}', expected 'Pending Accounts L1 Audit'.")

    # Mark all non-disputed items as Audited / Approved
    sanctioned_total = 0.0
    for it in batch.items:
        if it.status not in ("Disputed / Returned", "Returned to Employee", "Returned to Receptionist", "Returned to Accounts L1"):
            it.status = "Audited / Approved"
            sanctioned_total += flt(it.sanctioned_amount or it.claimed_amount)
            v_id = getattr(it, "voucher_no", None) or getattr(it, "employee_claim", None)
            if v_id and frappe.db.exists("Employee Reimbursement Claim", v_id):
                frappe.db.set_value(
                    "Employee Reimbursement Claim",
                    v_id,
                    {"status": "Pending Accounts L2", "weekly_audit_batch": batch.name},
                    update_modified=False,
                )
                try:
                    c_doc = frappe.get_doc("Employee Reimbursement Claim", v_id)
                    already_logged = any(
                        "Accounts L1 Audit" in (t.level_name or "") and batch.name in (t.remarks or "")
                        for t in (c_doc.approval_trail or [])
                    )
                    if not already_logged:
                        c_doc.append("approval_trail", {
                            "level_number": 6,
                            "level_name": "Accounts L1 Audit (Weekly Batch)",
                            "action_taken_by": user,
                            "action": "VERIFIED",
                            "action_timestamp": now_datetime(),
                            "remarks": f"Audited via Weekly Batch #{batch.name}. {remarks or ''}".strip(),
                        })
                        c_doc.flags.ignore_validate = True
                        c_doc.flags.ignore_links = True
                        c_doc.flags.ignore_validate_update_after_submit = True
                        c_doc.save(ignore_permissions=True)
                except Exception:
                    pass

    batch.status = "Pending Accounts Director"
    batch.accounts_l1_auditor = user
    batch.accounts_l1_audit_date = now_datetime()
    batch.accounts_l1_remarks = remarks or "Accounts L1 Tax & GST audit completed. Forwarded to Director."
    batch.total_sanctioned_amount = round(sanctioned_total, 2)

    batch.save(ignore_permissions=True)
    frappe.db.commit()

    # Notify Accounts Director (Level 5)
    try:
        notif.notify_accounts_director_on_weekly_batch_audited(batch.name)
    except Exception as e:
        frappe.log_error(f"Failed to notify Director for batch {batch.name}: {str(e)}", "AP Batch Error")

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "new_status": batch.status,
        "sanctioned_amount": batch.total_sanctioned_amount,
        "message": f"Batch {batch.name} audited by Accounts L1 (INR {batch.total_sanctioned_amount:,.2f}) and forwarded to Accounts Director."
    }


@frappe.whitelist()
def approve_accounts_director_weekly_batch(batch_name: str, remarks: Optional[str] = None) -> Dict[str, Any]:
    """
    Stage: Accounts Director (Level 5) signs off on the entire weekly batch -> Queues for Payment Release.
    """
    user = frappe.session.user

    # Concurrency Lock
    frappe.db.sql("SELECT name FROM `tabWeekly Accounts Audit Batch` WHERE name = %s FOR UPDATE", (batch_name,))

    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)

    if batch.status != "Pending Accounts Director":
        frappe.throw(f"Batch {batch_name} is in status '{batch.status}', expected 'Pending Accounts Director'.")

    batch.status = "Approved for Payment"
    batch.accounts_director = user
    batch.accounts_director_sign_date = now_datetime()

    # Role check: Allow Accounts Director or AP Director
    user_roles = frappe.get_roles(user)
    if not any(r in user_roles for r in ["Accounts Director", "AP Director", "System Manager", "Administrator"]):
        frappe.throw(_("Only Accounts Director or AP Director can sign off on the weekly accounts audit batch."))

    # Update all underlying vouchers to Approved for Payment (Multi-DocType support)
    for it in batch.items:
        if it.status == "Audited / Approved":
            v_type = getattr(it, "voucher_type", None) or "Employee Reimbursement Claim"
            if not frappe.db.exists(v_type, it.voucher_no):
                continue
            doc = frappe.get_doc(v_type, it.voucher_no)
            doc.status = "Approved for Payment"
            if hasattr(doc, "workflow_state"):
                doc.workflow_state = "Approved - Ready for Payment Release"
            if hasattr(doc, "sanctioned_amount"):
                doc.sanctioned_amount = flt(it.sanctioned_amount)
            if hasattr(doc, "net_payable_amount"):
                doc.net_payable_amount = flt(it.sanctioned_amount)
            if hasattr(doc, "accounts_l2_approver"):
                doc.accounts_l2_approver = user
            if hasattr(doc, "approval_trail"):
                doc.append("approval_trail", {
                    "level_number": 7,
                    "level_name": "Accounts Director Sign-Off (Weekly Batch)",
                    "action_taken_by": user,
                    "action": "APPROVED",
                    "action_timestamp": now_datetime(),
                    "remarks": f"Approved via Weekly Batch #{batch.name}. {remarks or ''}"
                })
            # Defensive auto-sanitize invalid payment_mode_used (e.g. legacy/typo 'fogo') to prevent Select validation abort
            valid_modes = {"GPAY / UPI", "Company Credit Card", "Personal Credit Card", "Cash", "Bank Transfer"}
            for row in (getattr(doc, "expense_lines", []) or getattr(doc, "items", [])):
                if hasattr(row, "payment_mode_used") and row.payment_mode_used and row.payment_mode_used not in valid_modes:
                    row.payment_mode_used = "GPAY / UPI"
            if hasattr(doc, "payment_mode_used") and doc.payment_mode_used and doc.payment_mode_used not in valid_modes:
                doc.payment_mode_used = "GPAY / UPI"

            doc.flags.ignore_permissions = True
            doc.flags.ignore_validate_update_after_submit = True
            doc.save()

    batch.save(ignore_permissions=True)
    frappe.db.commit()

    # Strict Maker-Checker Governance Protocol:
    # Payment Releaser is strictly NOT notified on Director Sign-Off.
    # Releaser is notified only after the Accounts Maker uploads the IDFC disbursal Excel to the IDFC Netbanking Corporate Portal and clicks 'Payment Release'.

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "new_status": batch.status,
        "message": f"Weekly Batch {batch.name} approved by Director. Queued for Payment Release (INR {batch.total_sanctioned_amount:,.2f})."
    }


@frappe.whitelist()
def release_weekly_payment_batch(batch_name: str, payment_reference: Optional[str] = None, remarks: Optional[str] = None) -> Dict[str, Any]:
    """
    Stage: Payment Releaser executes payment disbursal for the weekly batch:
    - Marks batch as Paid.
    - Marks all underlying claims as Paid.
    - Settles AP Spend Fingerprints.
    - Dispatches individual payment confirmation emails with UTR to each employee.
    """
    user = frappe.session.user

    # Concurrency Lock
    frappe.db.sql("SELECT name FROM `tabWeekly Accounts Audit Batch` WHERE name = %s FOR UPDATE", (batch_name,))

    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)

    if batch.status != "Approved for Payment":
        frappe.throw(f"Batch {batch_name} is in status '{batch.status}', expected 'Approved for Payment'.")

    ref = payment_reference or f"WEEKLY-DISBURSAL-{batch.week_number}"
    batch.status = "Paid"
    batch.payment_releaser = user
    batch.payment_reference = ref
    batch.payment_date = now_datetime()

    for it in batch.items:
        if it.status == "Audited / Approved":
            v_type = getattr(it, "voucher_type", None) or "Employee Reimbursement Claim"
            if not frappe.db.exists(v_type, it.voucher_no):
                continue
            claim = frappe.get_doc(v_type, it.voucher_no)
            claim.status = "Paid"
            if hasattr(claim, "workflow_state"):
                claim.workflow_state = "Payment Disbursed & Completed"
            claim.payment_reference = ref
            claim.payment_release_date = now_datetime()
            claim.payment_releaser = user
            if hasattr(claim, "approval_trail"):
                claim.append("approval_trail", {
                    "level_number": 8,
                    "level_name": "Payment Release (Weekly Batch Disbursal)",
                    "action_taken_by": user,
                    "action": "APPROVED",
                    "action_timestamp": now_datetime(),
                    "remarks": f"Disbursed via Weekly Batch #{batch.name}. Ref: {ref}."
                })
            valid_modes = {"GPAY / UPI", "Company Credit Card", "Personal Credit Card", "Cash", "Bank Transfer"}
            for row in (getattr(claim, "expense_lines", []) or getattr(claim, "items", [])):
                if hasattr(row, "payment_mode_used") and row.payment_mode_used and row.payment_mode_used not in valid_modes:
                    row.payment_mode_used = "GPAY / UPI"
            if hasattr(claim, "payment_mode_used") and claim.payment_mode_used and claim.payment_mode_used not in valid_modes:
                claim.payment_mode_used = "GPAY / UPI"

            claim.flags.ignore_permissions = True
            claim.flags.ignore_validate_update_after_submit = True
            claim.save()

            # Settle spend fingerprints
            frappe.db.sql(
                "UPDATE `tabAP Spend Fingerprint` SET status = 'SETTLED' WHERE document_name = %s AND document_type = %s",
                (claim.name, claim.doctype)
            )

            # Notify individual payee with UTR
            try:
                if hasattr(claim, "employee") and claim.employee:
                    notif.notify_employee_on_payment_released(claim.name, ref)
            except Exception as e:
                frappe.log_error(f"Failed to notify payee for payment {claim.name}: {str(e)}", "AP Disbursal Error")

    batch.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "payment_reference": ref,
        "total_disbursed": batch.total_sanctioned_amount,
        "message": f"Weekly Batch #{batch.name} disbursed successfully (INR {batch.total_sanctioned_amount:,.2f}). All vouchers marked as Paid."
    }


@frappe.whitelist()
def generate_friday_admin_batch(company: str, batch_date: Optional[str] = None) -> Dict[str, Any]:
    """
    Consolidates all Receptionist-verified claims for a company into a Weekly Admin Batch for Admin L1 & L2.
    Scheduled every Friday at 10:00 AM.
    """
    if not company:
        frappe.throw("Company Entity is required to generate a Weekly Admin Batch.")

    friday_date = get_current_friday(batch_date)
    week_str = friday_date.strftime("%Y-W%W")

    # Fetch all claims awaiting Admin review (verified by Receptionist throughout the week)
    claims = frappe.db.sql("""
        SELECT name, employee, employee_name, department, claim_category,
               posting_date, total_claim_amount, sanctioned_amount,
               bank_name, bank_account_number, bank_ifsc_code AS bank_ifsc
        FROM `tabEmployee Reimbursement Claim`
        WHERE company = %s
          AND status IN (
              'Queued in Admin Batch',
              'Pending Admin Batch',
              'Receptionist Verified',
              'Pending Admin L1',
              'Pending Admin L1 Review'
          )
        ORDER BY employee_name ASC, posting_date ASC
    """, (company,), as_dict=True)

    if not claims:
        return {
            "status": "NO_CLAIMS",
            "message": f"No claims currently pending Admin review for {company} on Friday {friday_date}."
        }

    # Check if a batch already exists for this Friday in Draft/Pending Admin status
    existing_batch_name = frappe.db.get_value(
        "Weekly Accounts Audit Batch",
        {"company": company, "batch_date": friday_date, "status": ["in", ["Draft", "Pending Admin L1 Review", "Pending Admin L2 Review"]]},
        "name"
    )

    if existing_batch_name:
        batch = frappe.get_doc("Weekly Accounts Audit Batch", existing_batch_name)
        batch.items = []  # Refresh items
    else:
        batch = frappe.new_doc("Weekly Accounts Audit Batch")
        batch.company = company
        batch.batch_date = friday_date
        batch.week_number = week_str
        batch.status = "Pending Admin L1 Review"

    total_claimed = 0.0
    total_sanctioned = 0.0
    unique_employees = set()

    for c in claims:
        claimed = flt(c.total_claim_amount)
        sanctioned = flt(c.sanctioned_amount or c.total_claim_amount)
        total_claimed += claimed
        total_sanctioned += sanctioned
        unique_employees.add(c.employee)

        receipt_count = frappe.db.count("File", {
            "attached_to_doctype": "Employee Reimbursement Claim",
            "attached_to_name": c.name
        }) or 1

        batch.append("items", {
            "voucher_type": "Employee Reimbursement Claim",
            "voucher_no": c.name,
            "employee_id": c.employee,
            "employee_name": c.employee_name,
            "department": c.department or "General",
            "bank_name": c.bank_name or "Salary Bank",
            "bank_account_number": c.bank_account_number or "",
            "bank_ifsc": c.bank_ifsc or "",
            "claim_category": c.claim_category or "General Expense",
            "claim_date": c.posting_date,
            "claimed_amount": claimed,
            "sanctioned_amount": sanctioned,
            "status": "Pending Audit",
            "receipt_count": receipt_count,
            "jv_number": getattr(c, "jv_number", None) or "",
            "jv_date": getattr(c, "jv_date", None)
        })

    batch.total_claims_count = len(claims)
    batch.total_employees_count = len(unique_employees)
    batch.total_claimed_amount = round(total_claimed, 2)
    batch.total_sanctioned_amount = round(total_sanctioned, 2)
    batch.total_disputed_amount = 0.0

    batch.save(ignore_permissions=True)
    frappe.db.commit()

    # Dispatch Single Consolidated Email to Admin L1
    try:
        notif.notify_admin_l1_on_weekly_batch_ready(batch.name)
    except Exception as e:
        frappe.log_error(f"Failed to send Admin L1 weekly batch notification for {batch.name}: {str(e)}", "AP Batch Error")

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "claims_count": len(claims),
        "employees_count": len(unique_employees),
        "total_amount": round(total_claimed, 2),
        "message": f"Weekly Admin Batch {batch.name} compiled with {len(claims)} claims for ₹ {total_claimed:,.2f}."
    }


@frappe.whitelist()
def generate_all_friday_admin_batches() -> Dict[str, Any]:
    """
    Cron Entrypoint: Scheduled every Friday at 10:00 AM.
    Generates weekly Admin review batches for all active companies.
    """
    companies = frappe.get_all("Company", pluck="name")
    results = {}
    for comp in companies:
        try:
            res = generate_friday_admin_batch(comp)
            results[comp] = res
        except Exception as e:
            results[comp] = {"status": "ERROR", "message": str(e)}
            frappe.log_error(f"Error generating Friday Admin batch for {comp}: {str(e)}", "AP Friday Admin Cron Error")
    return results


@frappe.whitelist()
def approve_admin_l1_weekly_batch(batch_name: str, remarks: Optional[str] = None) -> Dict[str, Any]:
    """
    Stage: Admin L1 Approver verifies the weekly batch operational & policy compliance -> Forwards to Admin L2.
    """
    user = frappe.session.user
    user_roles = frappe.get_roles(user) if user else []
    if "Admin L1 Approver" not in user_roles and "System Manager" not in user_roles and user not in ("Administrator", "administrator@example.com"):
        frappe.throw("Access Denied: Only Admin L1 Approver or System Manager can approve Admin L1 Batch.", frappe.PermissionError)

    frappe.db.sql("SELECT name FROM `tabWeekly Accounts Audit Batch` WHERE name = %s FOR UPDATE", (batch_name,))
    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)

    if batch.status not in ("Draft", "Pending Admin L1 Review"):
        frappe.throw(f"Batch {batch_name} is in status '{batch.status}', expected 'Pending Admin L1 Review'.")

    batch.status = "Pending Admin L2 Review"
    batch.admin_l1_approver = user
    batch.admin_l1_approval_date = now_datetime()
    batch.admin_l1_remarks = remarks or "Admin L1 operational compliance & policy limits verified."

    batch.save(ignore_permissions=True)
    frappe.db.commit()

    # Notify Admin L2 Department Head
    try:
        notif.notify_admin_l2_on_admin_l1_batch_approved(batch.name)
    except Exception as e:
        frappe.log_error(f"Failed to notify Admin L2 for batch {batch.name}: {str(e)}", "AP Batch Error")

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "new_status": batch.status,
        "message": f"Weekly Batch {batch.name} verified by Admin L1 and forwarded to Admin L2 Department Head."
    }


@frappe.whitelist()
def approve_admin_l2_weekly_batch(batch_name: str, remarks: Optional[str] = None) -> Dict[str, Any]:
    """
    Stage: Admin L2 Department Head signs off on the weekly batch -> Forwards to Accounts L1 for Friday 12:00 PM Audit.
    """
    user = frappe.session.user
    user_roles = frappe.get_roles(user) if user else []
    if "Admin L2 Approver" not in user_roles and "System Manager" not in user_roles and user not in ("Administrator", "administrator@example.com"):
        frappe.throw("Access Denied: Only Admin L2 Approver or System Manager can sign off Admin L2 Batch.", frappe.PermissionError)

    frappe.db.sql("SELECT name FROM `tabWeekly Accounts Audit Batch` WHERE name = %s FOR UPDATE", (batch_name,))
    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)

    if batch.status != "Pending Admin L2 Review":
        frappe.throw(f"Batch {batch_name} is in status '{batch.status}', expected 'Pending Admin L2 Review'.")

    batch.status = "Pending Accounts L1 Audit"
    batch.admin_l2_approver = user
    batch.admin_l2_approval_date = now_datetime()
    batch.admin_l2_remarks = remarks or "Admin L2 Department Head signed off. Forwarded to Accounts Audit."

    # Update all active vouchers in the batch to Admin L2 Approved
    for it in batch.items:
        if it.status not in ("Disputed / Returned", "Returned to Employee", "Returned to Receptionist"):
            try:
                doc = frappe.get_doc("Employee Reimbursement Claim", it.voucher_no)
                doc.flags.in_workflow_transition = True
                doc.flags.ignore_validate_update_after_submit = True
                doc.status = "Admin L2 Approved"
                doc.workflow_state = "Admin L2 Cleared - Queued for Accounts Audit"
                doc.admin_l2_approver = user
                doc.append("approval_trail", {
                    "level_number": 5,
                    "level_name": "Admin L2 Head Sign-Off (Weekly Batch)",
                    "action_taken_by": user,
                    "action": "APPROVED",
                    "action_timestamp": now_datetime(),
                    "remarks": f"Approved via Weekly Batch #{batch.name}. {remarks or ''}"
                })
                doc.save(ignore_permissions=True)
            except Exception as ex:
                frappe.log_error(f"Error updating voucher {it.voucher_no} on Admin L2 sign-off: {str(ex)}")

    batch.save(ignore_permissions=True)
    frappe.db.commit()

    # Notify Accounts L1 Auditor
    try:
        notif.notify_accounts_l1_on_weekly_batch_ready(batch.name)
    except Exception as e:
        frappe.log_error(f"Failed to notify Accounts L1 for batch {batch.name}: {str(e)}", "AP Batch Error")

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "new_status": batch.status,
        "message": f"Weekly Batch {batch.name} cleared by Admin L2 and forwarded to Accounts Audit."
    }


@frappe.whitelist()
def send_back_batch_item(batch_name: str, voucher_no: str, return_to: str, reason: str) -> Dict[str, Any]:
    """
    Universal Row-Level Send-Back for Admin L1, Admin L2, and Accounts:
    - Admin L1 / Admin L2 can send back a specific voucher directly to Employee or Receptionist.
    - Captures exact reason and isolates the row from the batch so healthy claims are not blocked.
    - Unlocks the claim document so the recipient can edit, correct proofs, and resubmit.
    """
    if not batch_name or not voucher_no or not reason or not reason.strip():
        frappe.throw("Batch Name, Voucher Number, and Return Reason are strictly mandatory.")

    user = frappe.session.user
    user_roles = frappe.get_roles(user) if user else []
    allowed_roles = ["Admin L1 Approver", "Admin L2 Approver", "Accounts L1 Auditor", "Accounts Director", "System Manager", "Administrator"]
    if not any(r in user_roles for r in allowed_roles) and user not in ("Administrator", "administrator@example.com"):
        frappe.throw("Access Denied: You are not authorized to return batch vouchers.", frappe.PermissionError)

    rt_low = str(return_to or "").strip().lower()
    if "accounts l1" in rt_low or "gokul" in rt_low:
        target = "Accounts L1"
    elif rt_low in ("receptionist", "front desk"):
        target = "Receptionist"
    else:
        target = "Employee"
    reason_clean = reason.strip()

    frappe.db.sql("SELECT name FROM `tabWeekly Accounts Audit Batch` WHERE name = %s FOR UPDATE", (batch_name,))
    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)

    found_item = None
    for it in batch.items:
        if it.voucher_no == voucher_no:
            found_item = it
            break

    if not found_item:
        frappe.throw(f"Voucher #{voucher_no} not found in Batch {batch_name}.")

    item_status = f"Returned to {target}"
    found_item.status = item_status
    found_item.dispute_reason = reason_clean
    found_item.return_to = target
    found_item.returned_by = user

    # Recalculate batch totals so unreturned claims are not blocked
    sanctioned_total = 0.0
    disputed_total = 0.0
    for it in batch.items:
        if it.status in ("Disputed / Returned", "Returned to Employee", "Returned to Receptionist", "Returned to Accounts L1"):
            disputed_total += flt(it.claimed_amount)
        else:
            sanctioned_total += flt(it.sanctioned_amount or it.claimed_amount)

    batch.total_sanctioned_amount = round(sanctioned_total, 2)
    batch.total_disputed_amount = round(disputed_total, 2)
    batch.save(ignore_permissions=True)

    # Unlock and return the individual claim document
    from ap_automation.services import employee_expense_approval_service
    employee_expense_approval_service.reject_claim_flexible(
        voucher_name=voucher_no,
        reason=reason_clean,
        return_to=target
    )

    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "voucher_no": voucher_no,
        "returned_to": target,
        "message": f"Voucher #{voucher_no} returned to {target} for correction. Remaining batch total: INR {batch.total_sanctioned_amount:,.2f}."
    }


@frappe.whitelist()
def notify_accounts_friday_handoff() -> Dict[str, Any]:
    """
    Cron Entrypoint: Scheduled every Friday at 12:00 PM.
    Checks all batches awaiting Accounts Audit and ensures notifications are dispatched.
    """
    friday_date = get_current_friday()
    batches = frappe.get_all(
        "Weekly Accounts Audit Batch",
        filters={"batch_date": friday_date, "status": "Pending Accounts L1 Audit"},
        pluck="name"
    )
    for b_name in batches:
        try:
            notif.notify_accounts_l1_on_weekly_batch_ready(b_name)
        except Exception as e:
            frappe.log_error(f"Error in Friday 12 PM Accounts handoff for {b_name}: {str(e)}")
    return {"status": "SUCCESS", "batches_notified": len(batches)}



@frappe.whitelist()
def set_voucher_jv(batch_name: str, voucher_no: str, jv_number: str, jv_date: Optional[str] = None) -> Dict[str, Any]:
    """
    Accounts L1 Auditor & Accounts Director endpoint:
    Sets or updates JV Number and JV Date for an individual voucher in the batch and updates the claim document.
    """
    user = frappe.session.user
    user_roles = frappe.get_roles(user) if user else []
    allowed_roles = ["Accounts L1 Auditor", "Accounts Director", "System Manager", "Administrator"]
    if not any(r in user_roles for r in allowed_roles) and user not in ("Administrator", "administrator@example.com"):
        frappe.throw("Access Denied: Only Accounts L1 Auditor, Accounts Director, or System Manager can assign or edit JV Number.", frappe.PermissionError)

    if not batch_name or not voucher_no:
        frappe.throw("Batch Name and Voucher Number are mandatory.")

    clean_jv = str(jv_number or "").strip()
    clean_date = getdate(jv_date or nowdate())

    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)
    found_item = None
    for it in batch.items:
        if it.voucher_no == voucher_no:
            it.jv_number = clean_jv
            it.jv_date = clean_date
            found_item = it
            break

    if not found_item:
        frappe.throw(f"Voucher #{voucher_no} not found in Batch {batch_name}.")

    batch.save(ignore_permissions=True)

    # Sync to Employee Reimbursement Claim
    if frappe.db.exists("Employee Reimbursement Claim", voucher_no):
        frappe.db.set_value(
            "Employee Reimbursement Claim",
            voucher_no,
            {"jv_number": clean_jv, "jv_date": clean_date},
            update_modified=False
        )

    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "voucher_no": voucher_no,
        "jv_number": clean_jv,
        "jv_date": str(clean_date),
        "message": f"JV #{clean_jv} ({clean_date.strftime('%d-%m-%Y')}) assigned to Voucher #{voucher_no}."
    }


@frappe.whitelist()
def bulk_assign_batch_jv(batch_name: str, start_jv_number: Any, jv_date: Optional[str] = None) -> Dict[str, Any]:
    """
    Accounts L1 Auditor & Accounts Director endpoint:
    Bulk auto-increments and assigns JV Numbers across all active vouchers in the batch in order.
    e.g. Starting JV 744 -> 744, 745, 746, 747...
    """
    user = frappe.session.user
    user_roles = frappe.get_roles(user) if user else []
    allowed_roles = ["Accounts L1 Auditor", "Accounts Director", "System Manager", "Administrator"]
    if not any(r in user_roles for r in allowed_roles) and user not in ("Administrator", "administrator@example.com"):
        frappe.throw("Access Denied: Only Accounts L1 Auditor, Accounts Director, or System Manager can assign or edit JV Numbers.", frappe.PermissionError)

    if not batch_name or start_jv_number is None:
        frappe.throw("Batch Name and Starting JV Number are mandatory.")

    clean_date = getdate(jv_date or nowdate())
    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)

    raw_str = str(start_jv_number).strip()
    is_numeric = raw_str.isdigit()
    cur_num = int(raw_str) if is_numeric else 1

    updated_count = 0
    for it in batch.items:
        if it.status in ("Disputed / Returned", "Returned to Employee", "Returned to Receptionist"):
            continue

        assigned_jv = str(cur_num) if is_numeric else f"{raw_str}-{updated_count + 1}"
        it.jv_number = assigned_jv
        it.jv_date = clean_date
        updated_count += 1
        if is_numeric:
            cur_num += 1

        # Sync to claim doc
        if it.voucher_no and frappe.db.exists("Employee Reimbursement Claim", it.voucher_no):
            frappe.db.set_value(
                "Employee Reimbursement Claim",
                it.voucher_no,
                {"jv_number": assigned_jv, "jv_date": clean_date},
                update_modified=False
            )

    batch.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "batch_name": batch_name,
        "updated_count": updated_count,
        "message": f"Successfully assigned JV numbers to {updated_count} vouchers starting from JV #{raw_str} ({clean_date.strftime('%d-%m-%Y')})."
    }


@frappe.whitelist()
def update_voucher_expense_head(batch_name: str, voucher_no: str, new_expense_head: str, reason: Optional[str] = None) -> Dict[str, Any]:
    """
    Accounts Auditors, Admin reviewers, and System Manager endpoint:
    Modifies or corrects the Expense Head during audit reconciliation or review.
    Updates the batch item, syncs with Employee Reimbursement Line rows, and records an audit trail.
    """
    user = frappe.session.user
    user_roles = set(frappe.get_roles(user)) if user else set()
    allowed_roles = {
        "Accounts L1 Auditor", "Accounts Director", "Accounts Manager", "Accounts User",
        "Admin L1 Approver", "Admin L2 Approver", "Admin Manager", "Receptionist",
        "System Manager", "Administrator"
    }
    has_write_perm = frappe.has_permission("Weekly Accounts Audit Batch", "write") or bool(user_roles.intersection(allowed_roles))
    if not has_write_perm and user not in ("Administrator", "administrator@example.com"):
        frappe.throw("Access Denied: You do not have permission to modify Expense Head.", frappe.PermissionError)

    if not batch_name or not voucher_no or not new_expense_head:
        frappe.throw("Batch Name, Voucher Number, and New Expense Head are mandatory.")

    clean_head = str(new_expense_head).strip()

    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)
    found_item = None
    for it in batch.items:
        if it.voucher_no == voucher_no:
            it.expense_head = clean_head
            found_item = it
            break

    if not found_item:
        frappe.throw(f"Voucher #{voucher_no} not found in Batch {batch_name}.")

    batch.save(ignore_permissions=True)

    # Sync intelligently to Employee Reimbursement Claim lines without overwriting distinct Hotel/Food heads
    if frappe.db.exists("Employee Reimbursement Claim", voucher_no):
        claim_doc = frappe.get_doc("Employee Reimbursement Claim", voucher_no)
        old_head = None
        protected_keywords = ("HOTEL", "LODGING", "ACCOMMODATION", "STAY", "FOOD", "MEAL", "DINNER", "LUNCH")
        updated_heads = []
        for row in claim_doc.expense_lines:
            cur_line_head = str(getattr(row, "expense_head", "") or "").strip().upper()
            row_desc = f"{getattr(row, 'expense_type', '') or ''} {getattr(row, 'description', '') or ''} {getattr(row, 'merchant_name', '') or ''}".upper()
            if not old_head and cur_line_head:
                old_head = cur_line_head

            # Preserve Hotel / Food lines when Accounts sets TRAVEL EXPENSES at voucher level
            if clean_head.upper() == "TRAVEL EXPENSES":
                is_hotel_line = ("HOTEL" in cur_line_head) or any(k in row_desc for k in ("HOTEL", "LODGING", "ACCOMMODATION", "RESORT", "OYO", "AIRBNB"))
                is_food_line = ("FOOD" in cur_line_head)
                if is_hotel_line:
                    if not cur_line_head:
                        row.expense_head = "HOTEL EXPENSES"
                    updated_heads.append(row.expense_head)
                    continue
                if is_food_line:
                    updated_heads.append(cur_line_head)
                    continue

            # Only overwrite blank/unclassified lines or lines matching the previous primary head
            if not cur_line_head or cur_line_head == (old_head or "").upper() or cur_line_head == clean_head.upper():
                row.expense_head = clean_head
            updated_heads.append(str(row.expense_head or clean_head).strip().upper())

        distinct_heads = list(dict.fromkeys([h for h in updated_heads if h]))
        if distinct_heads:
            found_item.expense_head = " + ".join(distinct_heads)
            batch.save(ignore_permissions=True)

        trail_msg = f"Expense Head updated from '{old_head or 'Unassigned'}' to '{found_item.expense_head}' by {user} during Accounts Audit."
        if reason:
            trail_msg += f" Reason: {reason}"

        claim_doc.add_comment("Edit", trail_msg)
        claim_doc.flags.ignore_permissions = True
        claim_doc.flags.in_workflow_transition = True
        claim_doc.save(ignore_permissions=True)

    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "voucher_no": voucher_no,
        "expense_head": clean_head,
        "message": f"Expense Head updated to '{clean_head}' for Voucher #{voucher_no}."
    }



@frappe.whitelist()
def preview_eligible_claims_count(
    company: str,
    cut_off_date: Optional[str] = None,
    stage_target: str = "Receptionist Verified",
    batch_name: Optional[str] = None
) -> Dict[str, Any]:
    """
    Returns live count and total amount of claims matching the company and cut-off date.
    Used by the UI Fetch Claims Dialog for instant interactive preview.
    """
    if not company:
        return {"eligible_count": 0, "total_amount": 0.0, "message": "Select a company entity."}

    c_date = getdate(cut_off_date or nowdate())
    cut_off_dt = f"{c_date} 23:59:59"

    if stage_target == "Receptionist Verified":
        statuses = [
            "Queued in Admin Batch", "Queued for Friday Admin Review",
            "Pending Admin Batch", "Receptionist Verified",
            "Pending Admin L1", "Pending Admin L1 Review"
        ]
        date_filter = """
            AND (
                (c.receptionist_verified_on IS NOT NULL AND c.receptionist_verified_on <= %(cut_off_dt)s)
                OR (c.receptionist_verified_on IS NULL AND c.posting_date <= %(c_date)s)
            )
        """
    else:
        statuses = [
            "Admin L2 Approved", "Pending Accounts L1",
            "Pending Accounts L1 Review", "Pending Accounts L1 Audit",
            "Queued in Accounts Batch", "Friday Accounts Queue",
            "Pending Weekly Accounts Batch"
        ]
        date_filter = "AND c.posting_date <= %(c_date)s"

    status_tuple = tuple(statuses)
    batch_cond = ""
    params = {
        "company": company,
        "c_date": str(c_date),
        "cut_off_dt": cut_off_dt,
        "status_tuple": status_tuple
    }

    if batch_name:
        params["batch_name"] = batch_name
        batch_cond = "AND b.name != %(batch_name)s"

    sql = f"""
        SELECT COUNT(c.name) as cnt, SUM(c.total_claim_amount) as total
        FROM `tabEmployee Reimbursement Claim` c
        WHERE c.company = %(company)s
          AND c.status IN %(status_tuple)s
          {date_filter}
          AND c.name NOT IN (
              SELECT it.voucher_no
              FROM `tabWeekly Accounts Audit Item` it
              JOIN `tabWeekly Accounts Audit Batch` b ON it.parent = b.name
              WHERE b.docstatus < 2
                AND b.status NOT IN ('Cancelled', 'Paid')
                AND it.status NOT IN ('Disputed / Returned', 'Returned to Employee', 'Returned to Receptionist')
                {batch_cond}
          )
    """

    res = frappe.db.sql(sql, params, as_dict=True)
    cnt = int(res[0].cnt or 0) if res else 0
    tot = float(res[0].total or 0.0) if res else 0.0

    return {
        "eligible_count": cnt,
        "total_amount": round(tot, 2),
        "cut_off_date": str(c_date),
        "message": f"{cnt} eligible claim(s) found totaling INR {tot:,.2f} up to cut-off {c_date}."
    }


@frappe.whitelist()
def fetch_eligible_claims_for_batch(
    batch_name: str,
    cut_off_date: Optional[str] = None,
    stage_target: str = "Receptionist Verified",
    sync_mode: str = "Safe Append",
    company: Optional[str] = None
) -> Dict[str, Any]:
    """
    On-Demand Mid-Week & Friday Ingestion Engine for Weekly Accounts Audit Batch:
    1. Enforces strict cut-off date boundary (posting_date / receptionist_verified_on <= cut_off_date).
    2. Multi-Batch Collision Shield: prevents duplicate pulling of claims active in other batches.
    3. Dispute Re-entry: allows previously disputed claims to be ingested once re-verified by Receptionist.
    4. Safe Append mode preserves already audited/disputed items in the current batch.
    5. Links batch_name on each claim (weekly_audit_batch) for full transparency.
    """
    user = frappe.session.user
    user_roles = frappe.get_roles(user)
    allowed_roles = [
        "Admin L1 Approver", "Admin L2 Approver", "Accounts L1 Auditor",
        "Accounts Director", "AP Director", "System Manager", "Administrator"
    ]
    if not any(r in user_roles for r in allowed_roles):
        frappe.throw(_("You do not have permission to fetch claims into this weekly batch."))

    if not batch_name:
        frappe.throw(_("Batch Name is required."))

    # Concurrency Lock
    frappe.db.sql("SELECT name FROM `tabWeekly Accounts Audit Batch` WHERE name = %s FOR UPDATE", (batch_name,))
    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)

    if batch.status in ("Approved for Payment", "Paid", "Cancelled"):
        frappe.throw(_("Cannot fetch claims into a batch that is already in status '{0}'.").format(batch.status))

    target_company = company or batch.company
    if not target_company:
        frappe.throw(_("Company Entity is required to fetch weekly claims."))

    c_date = getdate(cut_off_date or batch.batch_date or nowdate())
    cut_off_dt = f"{c_date} 23:59:59"

    if stage_target == "Receptionist Verified":
        statuses = (
            "Queued in Admin Batch", "Queued for Friday Admin Review",
            "Pending Admin Batch", "Receptionist Verified",
            "Pending Admin L1", "Pending Admin L1 Review"
        )
        date_filter = """
            AND (
                (c.receptionist_verified_on IS NOT NULL AND c.receptionist_verified_on <= %(cut_off_dt)s)
                OR (c.receptionist_verified_on IS NULL AND c.posting_date <= %(c_date)s)
            )
        """
    else:
        statuses = (
            "Admin L2 Approved", "Pending Accounts L1",
            "Pending Accounts L1 Review", "Pending Accounts L1 Audit",
            "Queued in Accounts Batch", "Friday Accounts Queue",
            "Pending Weekly Accounts Batch"
        )
        date_filter = "AND c.posting_date <= %(c_date)s"

    params = {
        "company": target_company,
        "c_date": str(c_date),
        "cut_off_dt": cut_off_dt,
        "status_tuple": statuses,
        "batch_name": batch.name
    }

    # Strict query with Collision Shield
    query = f"""
        SELECT c.name, c.employee, c.employee_name, c.department, c.claim_category,
               c.posting_date, c.total_claim_amount, c.sanctioned_amount,
               c.bank_name, c.bank_account_number, c.bank_ifsc_code AS bank_ifsc,
               c.jv_number, c.jv_date, c.receptionist_verified_on
        FROM `tabEmployee Reimbursement Claim` c
        WHERE c.company = %(company)s
          AND c.status IN %(status_tuple)s
          {date_filter}
          AND c.name NOT IN (
              SELECT it.voucher_no
              FROM `tabWeekly Accounts Audit Item` it
              JOIN `tabWeekly Accounts Audit Batch` b ON it.parent = b.name
              WHERE b.docstatus < 2
                AND b.status NOT IN ('Cancelled', 'Paid')
                AND it.status NOT IN ('Disputed / Returned', 'Returned to Employee', 'Returned to Receptionist')
                AND b.name != %(batch_name)s
          )
        ORDER BY c.employee_name ASC, c.posting_date ASC
    """

    claims = frappe.db.sql(query, params, as_dict=True)

    if sync_mode == "Fresh Sync":
        # Keep items that have already been audited or disputed; remove pending un-audited items
        batch.items = [it for it in batch.items if it.status in ("Audited / Approved", "Disputed / Returned")]

    existing_vouchers = {it.voucher_no for it in batch.items}
    added_count = 0

    for c in claims:
        if c.name in existing_vouchers:
            continue

        claimed = flt(c.total_claim_amount)
        sanctioned = flt(c.sanctioned_amount or c.total_claim_amount)

        # Count attachments
        receipt_count = frappe.db.count("File", {
            "attached_to_doctype": "Employee Reimbursement Claim",
            "attached_to_name": c.name
        }) or 1

        # Determine Primary Expense Head (leave empty for Accounts L1 audit if unclassified)
        valid_accounting_heads = {
            "STAFF WELFARE", "FOOD EXPENSES", "HOTEL EXPENSES", "OFFICE EXPENSES", "OFFICE EXPENSES - GROCERY",
            "OFFICE EXPENSES - POOJA", "PRINTING & STATIONARY", "COURIER CHARGES",
            "POWER & FUEL EXPENSES", "TRAVEL EXPENSES", "OTHER EXPENSES", "OTHER / VENDOR LEDGER"
        }
        line_heads = frappe.db.sql("""
            SELECT DISTINCT expense_head
            FROM `tabEmployee Reimbursement Line`
            WHERE parent = %s AND expense_head IS NOT NULL AND expense_head != ''
            ORDER BY idx ASC
        """, (c.name,), pluck=True)
        distinct_valid_heads = []
        for lh in (line_heads or []):
            lh_up = str(lh).strip().upper()
            if lh_up in valid_accounting_heads and lh_up not in distinct_valid_heads:
                distinct_valid_heads.append(lh_up)
        primary_head = " + ".join(distinct_valid_heads) if distinct_valid_heads else ""

        batch.append("items", {
            "voucher_type": "Employee Reimbursement Claim",
            "voucher_no": c.name,
            "employee_id": c.employee,
            "employee_name": c.employee_name,
            "department": c.department or "General",
            "bank_name": c.bank_name or "Salary Bank",
            "bank_account_number": c.bank_account_number or "",
            "bank_ifsc": c.bank_ifsc or "",
            "claim_category": c.claim_category or "General Expense",
            "expense_head": primary_head,
            "claim_date": c.posting_date,
            "claimed_amount": claimed,
            "sanctioned_amount": sanctioned,
            "status": "Pending Audit",
            "receipt_count": receipt_count,
            "jv_number": getattr(c, "jv_number", None) or "",
            "jv_date": getattr(c, "jv_date", None)
        })

        existing_vouchers.add(c.name)
        added_count += 1

        # Link batch on individual claim for instant visibility
        frappe.db.set_value(
            "Employee Reimbursement Claim",
            c.name,
            "weekly_audit_batch",
            batch.name,
            update_modified=False
        )

    # Recalculate batch summary totals
    total_claimed = 0.0
    total_sanctioned = 0.0
    total_disputed = 0.0
    unique_employees = set()

    for it in batch.items:
        # Refresh live claim amounts for existing items so batch never drifts from edited claims
        if getattr(it, "voucher_no", None) and frappe.db.exists("Employee Reimbursement Claim", it.voucher_no):
            live_cl = frappe.db.get_value(
                "Employee Reimbursement Claim",
                it.voucher_no,
                ["total_claim_amount", "sanctioned_amount", "net_payable_amount"],
                as_dict=True,
            )
            if live_cl:
                it.claimed_amount = round(flt(live_cl.total_claim_amount), 2)
                live_net = flt(live_cl.net_payable_amount if live_cl.net_payable_amount is not None else live_cl.sanctioned_amount)
                if live_net >= 0:
                    it.sanctioned_amount = round(live_net, 2)
            if batch.status in ("Draft", "Pending Accounts L1 Audit"):
                cur_claim_st = frappe.db.get_value("Employee Reimbursement Claim", it.voucher_no, "status")
                if cur_claim_st == "Admin L2 Approved":
                    frappe.db.set_value(
                        "Employee Reimbursement Claim",
                        it.voucher_no,
                        {"status": "Pending Accounts L1", "weekly_audit_batch": batch.name},
                        update_modified=False,
                    )
        c_amt = flt(it.claimed_amount)
        s_amt = flt(it.sanctioned_amount or it.claimed_amount)
        total_claimed += c_amt

        if it.status == "Disputed / Returned":
            total_disputed += c_amt
        else:
            total_sanctioned += s_amt

        if it.employee_id:
            unique_employees.add(it.employee_id)

    batch.total_claims_count = len(batch.items)
    batch.total_employees_count = len(unique_employees)
    batch.total_claimed_amount = round(total_claimed, 2)
    batch.total_sanctioned_amount = round(total_sanctioned, 2)
    batch.total_disputed_amount = round(total_disputed, 2)

    batch.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "added_count": added_count,
        "total_claims_count": batch.total_claims_count,
        "total_sanctioned_amount": batch.total_sanctioned_amount,
        "cut_off_date": str(c_date),
        "message": _("Fetched {0} new claim(s) (Cut-Off: {1}). Total batch claims: {2} (INR {3:,.2f}).").format(
            added_count, c_date, batch.total_claims_count, batch.total_sanctioned_amount
        )
    }



@frappe.whitelist()
def trigger_batch_payment_release_notification(batch_name: str):
    """
    Maker-Checker Handoff:
    Invoked by the Maker (Accounts) after uploading the weekly reimbursement disbursal file to the IDFC Portal.
    Dynamically resolves the designated AP Director (TO) and Accounts Director (CC) strictly from the AP Approval Matrix,
    stamps immutable audit logs, updates payment release flags, and sends official notification email with direct batch link.
    """
    if not batch_name:
        frappe.throw(_("Batch Name is required."))

    doc = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)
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
def return_batch_to_accounts_l1(batch_name: str, remarks: str) -> Dict[str, Any]:
    """
    Allows Accounts Director (Anshul Sir) to return the entire Weekly Accounts Audit Batch
    from 'Pending Accounts Director' back to 'Pending Accounts L1 Audit' (Gokul) with comments & email.
    """
    if not batch_name or not frappe.db.exists("Weekly Accounts Audit Batch", batch_name):
        frappe.throw(f"Weekly Accounts Audit Batch '{batch_name}' not found.")
    if not remarks or len(remarks.strip()) < 5:
        frappe.throw("Please enter return comments for Accounts L1.")

    user = frappe.session.user
    allowed = {"Accounts Director", "AP Director", "Accounts Manager", "System Manager", "Administrator"}
    if user != "Administrator" and not (allowed & set(frappe.get_roles(user))):
        frappe.throw("Access Denied: Only Accounts Director can return the batch to Accounts L1.", frappe.PermissionError)

    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)
    batch.status = "Pending Accounts L1 Audit"
    batch.save(ignore_permissions=True)

    batch.add_comment(
        "Comment",
        text=f"↩️ <b>Returned to Accounts L1 by {user}:</b> {frappe.utils.escape_html(remarks.strip())}",
    )
    frappe.db.commit()

    # Notify Accounts L1 from AP Approval Matrix
    try:
        l1_emails = []
        matrices = frappe.get_all(
            "AP Approval Matrix",
            filters={"company": batch.company, "document_lane": "Employee Reimbursement Claim", "is_active": 1},
            pluck="name",
        )
        for m_name in matrices:
            for lv in frappe.get_all("AP Approval Level", filters={"parent": m_name}, fields=["level_name", "designated_approver"]):
                if "accounts l1" in (lv.level_name or "").lower() and lv.designated_approver:
                    if lv.designated_approver not in l1_emails:
                        l1_emails.append(lv.designated_approver)
        if not l1_emails:
            for u in set(frappe.get_all("Has Role", filters={"role": "Accounts L1 Auditor", "parenttype": "User"}, pluck="parent")):
                if u not in ("Administrator", "Guest") and frappe.db.get_value("User", u, "enabled"):
                    l1_emails.append(u)
        if l1_emails:
            b_url = frappe.utils.get_url_to_form("Weekly Accounts Audit Batch", batch.name)
            frappe.sendmail(
                recipients=l1_emails,
                subject=f"[Returned to Accounts L1] Weekly Audit Batch {batch.name} ({batch.company})",
                message=(
                    f"<p>Weekly Accounts Audit Batch <b>{batch.name}</b> ({batch.company}) was returned to <b>Accounts L1</b> by <b>{user}</b>.</p>"
                    f"<p><b>Director Comments:</b> {frappe.utils.escape_html(remarks.strip())}</p>"
                    f"<p><a href='{b_url}' style='display:inline-block;padding:8px 16px;background:#2563eb;color:#fff;text-decoration:none;border-radius:6px;font-weight:700;'>Open Weekly Audit Batch</a></p>"
                ),
                reference_doctype="Weekly Accounts Audit Batch",
                reference_name=batch.name,
            )
    except Exception as e:
        frappe.log_error(f"Weekly Batch return to L1 email warning ({batch.name}): {e}", "Weekly Batch Return Email")

    return {
        "status": "SUCCESS",
        "batch_name": batch.name,
        "new_status": batch.status,
        "message": f"Batch {batch.name} returned to Accounts L1 for review.",
    }


@frappe.whitelist()
def get_batch_manager_approvals(batch_name: str) -> Dict[str, Any]:
    """
    Returns Reporting Manager / Department approval details for every Employee Reimbursement Claim
    in the given Weekly Accounts Audit Batch so Finance/Accounts (Gokul & Anshul Sir) can verify
    manager/department approval at a glance.
    """
    if not batch_name or not frappe.db.exists("Weekly Accounts Audit Batch", batch_name):
        return {}

    vouchers = frappe.get_all(
        "Weekly Accounts Audit Item",
        filters={"parent": batch_name},
        pluck="voucher_no",
    )
    vouchers = [v for v in set(vouchers) if v]
    if not vouchers:
        return {}

    claims = frappe.get_all(
        "Employee Reimbursement Claim",
        filters={"name": ["in", vouchers]},
        fields=["name", "department", "reporting_manager", "manager_user_id", "manager_approver", "pre_approval_attachment", "status", "claim_remarks", "purpose_of_visit", "claim_category", "is_per_diem_claimed", "per_diem_amount", "dinner_allowance_amount", "total_leg_mileage_amount", "total_toll_parking_amount", "sanctioned_amount", "total_claim_amount"],
    )

    trails = frappe.get_all(
        "AP Approval Trail",
        filters={"parenttype": "Employee Reimbursement Claim", "parent": ["in", vouchers]},
        fields=["parent", "level_number", "level_name", "action_taken_by", "action", "action_timestamp", "remarks"],
        order_by="action_timestamp asc",
    )
    trail_by_parent = {}
    for t in trails:
        trail_by_parent.setdefault(t.parent, []).append(t)

    # Cache user full names & employee names in bulk
    user_ids = set()
    emp_ids = set()
    for c in claims:
        if c.manager_user_id:
            user_ids.add(c.manager_user_id)
        if c.manager_approver:
            user_ids.add(c.manager_approver)
        if c.reporting_manager:
            emp_ids.add(c.reporting_manager)
    for t in trails:
        if t.action_taken_by:
            user_ids.add(t.action_taken_by)

    user_names = {}
    if user_ids:
        for u in frappe.get_all("User", filters={"name": ["in", list(user_ids)]}, fields=["name", "full_name"]):
            user_names[u.name] = u.full_name or u.name

    emp_names = {}
    if emp_ids:
        for e in frappe.get_all("Employee", filters={"name": ["in", list(emp_ids)]}, fields=["name", "employee_name"]):
            emp_names[e.name] = e.employee_name or e.name

    result = {}
    for c in claims:
        t_rows = trail_by_parent.get(c.name, [])
        mgr_row = None
        for t in t_rows:
            lvl_low = (t.level_name or "").lower()
            act_up = (t.action or "").upper()
            is_submission = ("submission" in lvl_low or "submitted" in lvl_low or "employee claim" in lvl_low)
            if not is_submission and act_up in ("APPROVED", "VERIFIED") and ("manager" in lvl_low or "hod" in lvl_low or "department" in lvl_low or t.level_number == 2):
                mgr_row = t
                break

        if mgr_row:
            mgr_email = mgr_row.action_taken_by or ""
            mgr_display = user_names.get(mgr_email) or mgr_email
            ts_str = frappe.utils.format_datetime(mgr_row.action_timestamp, "dd-MM-yyyy HH:mm") if mgr_row.action_timestamp else ""
            result[c.name] = {
                "approved": True,
                "manager_name": mgr_display,
                "manager_email": mgr_email,
                "department": c.department or "",
                "approved_on": ts_str,
                "remarks": (mgr_row.remarks or "").strip(),
                "pre_approval_attachment": c.pre_approval_attachment or "",
            }
        else:
            fallback_mgr = (
                user_names.get(c.manager_approver)
                or user_names.get(c.manager_user_id)
                or emp_names.get(c.reporting_manager)
                or c.manager_approver
                or c.reporting_manager
                or ""
            )
            result[c.name] = {
                "approved": False,
                "manager_name": fallback_mgr,
                "manager_email": c.manager_approver or c.manager_user_id or "",
                "department": c.department or "",
                "approved_on": "",
                "remarks": "",
                "pre_approval_attachment": c.pre_approval_attachment or "",
            }

        # Attach Claim Remarks & Separate Travel / Food / Hotel Expense Totals
        result[c.name]["claim_remarks"] = (getattr(c, "claim_remarks", None) or getattr(c, "purpose_of_visit", None) or "").strip()
        breakdown = _compute_voucher_expense_split(c)
        result[c.name]["travel_total"] = breakdown["travel_total"]
        result[c.name]["food_total"] = breakdown["food_total"]
        result[c.name]["hotel_total"] = breakdown["hotel_total"]
        result[c.name]["other_total"] = breakdown["other_total"]
        result[c.name]["per_diem_amount"] = breakdown["per_diem_amount"]

    return result


def _compute_voucher_expense_split(claim_row) -> Dict[str, float]:
    """Computes separate Travel, Food (incl. Per Diem), Hotel, and Other totals for a claim."""
    v_name = claim_row.name
    travel_total = 0.0
    food_total = 0.0
    hotel_total = 0.0
    other_total = 0.0

    # 1. Per Diem counts as Food Expenses
    pd_amt = flt(getattr(claim_row, "per_diem_amount", 0.0)) if getattr(claim_row, "is_per_diem_claimed", 0) else 0.0
    food_total += pd_amt

    # 2. Client Visit Travel legs count as Travel Expenses
    cat = str(getattr(claim_row, "claim_category", "") or "")
    if cat == "Client Visit Travel":
        travel_total += flt(getattr(claim_row, "total_leg_mileage_amount", 0.0)) + flt(getattr(claim_row, "total_toll_parking_amount", 0.0))
    elif cat == "Dinner Allowance":
        food_total += flt(getattr(claim_row, "dinner_allowance_amount", 0.0))

    # 3. Classify each Expense Line individually (never collapsing Hotel into Travel!)
    lines = frappe.get_all(
        "Employee Reimbursement Line",
        filters={"parent": v_name},
        fields=["expense_head", "expense_type", "description", "merchant_name", "amount"],
    )
    hotel_kw = ("HOTEL", "LODGING", "ACCOMMODATION", "STAY", "RESORT", "OYO", "AIRBNB", "ROOM RENT")
    food_kw = ("FOOD", "MEAL", "DINNER", "LUNCH", "BREAKFAST", "RESTAURANT", "CAFE", "SNACK", "TEA", "COFFEE", "SWIGGY", "ZOMATO", "REFRESHMENT", "TEAM LUNCH")
    travel_kw = ("TRAVEL", "CAB", "TAXI", "UBER", "OLA", "RAPIDO", "AUTO", "FLIGHT", "AIR", "TRAIN", "RAIL", "BUS", "METRO", "FUEL", "PETROL", "DIESEL", "TOLL", "PARKING", "CONVEYANCE", "MILEAGE", "TICKET")

    for ln in lines:
        amt = flt(ln.amount)
        if amt <= 0:
            continue
        head = str(ln.expense_head or "").strip().upper()
        text_blob = f"{head} {ln.expense_type or ''} {ln.description or ''} {ln.merchant_name or ''}".upper()

        if "HOTEL" in head or any(k in text_blob for k in hotel_kw):
            hotel_total += amt
        elif "FOOD" in head or cat == "Team Lunch / Outing" or any(k in text_blob for k in food_kw):
            food_total += amt
        elif "TRAVEL" in head or any(k in text_blob for k in travel_kw):
            travel_total += amt
        else:
            other_total += amt

    return {
        "travel_total": round(travel_total, 2),
        "food_total": round(food_total, 2),
        "hotel_total": round(hotel_total, 2),
        "other_total": round(other_total, 2),
        "per_diem_amount": round(pd_amt, 2),
    }
