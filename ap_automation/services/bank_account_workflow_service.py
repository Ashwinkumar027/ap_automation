# Copyright (c) 2026, Quanti and contributors
# For license information, please see license.txt

from typing import Dict, Any, Optional
import re
import json
import urllib.request
import urllib.error
import frappe
from frappe import _
from frappe.utils import now_datetime, flt


@frappe.whitelist()
def verify_ifsc_against_public_directory(ifsc_code: str, expected_bank_name: Optional[str] = None) -> Dict[str, Any]:
    """
    Validates Indian IFSC format and verifies it against the free public Razorpay IFSC directory
    (https://ifsc.razorpay.com/<IFSC>). Falls back gracefully if network is unavailable.
    """
    code = (ifsc_code or "").strip().upper()
    if not re.match(r"^[A-Z]{4}0[A-Z0-9]{6}$", code):
        return {
            "valid": False,
            "error": f"Invalid IFSC format '{code}'. Must be 11 characters (e.g., HDFC0001234).",
        }

    url = f"https://ifsc.razorpay.com/{code}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "AP-Automation/1.0"})
        with urllib.request.urlopen(req, timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            official_bank = (data.get("BANK") or "").strip()
            if expected_bank_name and official_bank:
                exp_clean = expected_bank_name.strip().lower()
                off_clean = official_bank.lower()
                # Check if at least the primary bank keyword overlaps
                exp_first = exp_clean.split()[0] if exp_clean else ""
                if exp_first and exp_first not in off_clean and off_clean not in exp_clean:
                    return {
                        "valid": False,
                        "bank": official_bank,
                        "branch": data.get("BRANCH", ""),
                        "error": f"IFSC '{code}' belongs to '{official_bank}', which does not match Bank Name '{expected_bank_name}'.",
                    }
            return {
                "valid": True,
                "bank": official_bank,
                "branch": data.get("BRANCH", ""),
                "city": data.get("CITY", ""),
                "state": data.get("STATE", ""),
            }
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {
                "valid": False,
                "error": f"IFSC Code '{code}' was not found in the public RBI/NPCI IFSC directory.",
            }
        return {"valid": True, "warning": f"IFSC directory returned HTTP {e.code}; format validated."}
    except Exception:
        # Offline / timeout fallback: allow valid format without blocking operations
        return {"valid": True, "warning": "IFSC directory unreachable; format validated."}


def get_current_user_roles():
    return frappe.get_roles(frappe.session.user)


def is_system_manager():
    roles = get_current_user_roles()
    return "System Manager" in roles or frappe.session.user == "Administrator"


@frappe.whitelist()
def submit_bank_account_for_approval(bank_account_name: str) -> Dict[str, Any]:
    """
    Step 1: Receptionist / Creator submits newly entered vendor bank account for review.
    Transitions status to 'Pending Assistant Admin Manager'.
    """
    if not bank_account_name or not frappe.db.exists("Bank Account", bank_account_name):
        frappe.throw(_(f"Bank Account '{bank_account_name}' not found."))

    ba = frappe.get_doc("Bank Account", bank_account_name)
    current_status = getattr(ba, "approval_status", None) or "Draft"

    if current_status not in ("Draft", "Rejected", "", None):
        frappe.throw(_(f"Only Draft or Rejected bank accounts can be submitted. Current status: '{current_status}'."))

    if not getattr(ba, "bank_account_no", None):
        frappe.throw(_("Bank Account Number is required."))
    if not getattr(ba, "branch_code", None):
        frappe.throw(_("Bank IFSC Code is required."))
    ifsc_check = verify_ifsc_against_public_directory(ba.branch_code, getattr(ba, "bank", None))
    if not ifsc_check.get("valid"):
        frappe.throw(_(ifsc_check.get("error") or "Invalid IFSC Code."))
    if not getattr(ba, "bank_proof_attachment", None):
        # Also check File attachments
        attached = frappe.db.get_value("File", {"attached_to_doctype": "Bank Account", "attached_to_name": ba.name}, "file_url")
        if not attached:
            frappe.throw(_("Bank proof attachment (cancelled cheque or passbook) is required before submitting for approval."))

    vendor_team = "Other Team"
    if getattr(ba, "party_type", None) == "Supplier" and getattr(ba, "party", None):
        vendor_team = frappe.db.get_value("Supplier", ba.party, "vendor_for_team") or "Other Team"

    target_status = "Pending Assistant Admin Manager" if vendor_team == "Admin Team" else "Pending Manager Approval"
    ba.approval_status = target_status
    ba.submitted_by = frappe.session.user
    ba.submitted_on = now_datetime()
    ba.flags.ignore_permissions = True
    ba.flags.from_bank_account_workflow = True
    ba.save()

    # Timeline comment in simple English (no emoji)
    ba.add_comment(
        "Comment",
        f"Bank account submitted for approval by {frappe.session.user} (Team: {vendor_team}). Status transitioned to {target_status}."
    )

    try:
        from ap_automation.services.notification_service import notify_bank_account_stage_transition
        notify_bank_account_stage_transition(ba.name, "Draft", target_status)
    except Exception as e:
        frappe.log_error(f"Bank account submission notification error: {e}")

    return {
        "status": "success",
        "message": f"Bank Account #{ba.name} submitted for review ({target_status}).",
        "approval_status": ba.approval_status
    }


@frappe.whitelist()
def approve_bank_account_by_manager(bank_account_name: str, comments: Optional[str] = None) -> Dict[str, Any]:
    """
    Step 2 (Other Team): Manager approves bank account and forwards to Accounts Verification.
    """
    if not bank_account_name or not frappe.db.exists("Bank Account", bank_account_name):
        frappe.throw(_(f"Bank Account '{bank_account_name}' not found."))

    roles = get_current_user_roles()
    if not (is_system_manager() or any(r in roles for r in ["Employee", "Department Manager", "AP Director"])):
        frappe.throw(_("Access Denied: Only Manager or Employee approvers can approve this stage."))

    ba = frappe.get_doc("Bank Account", bank_account_name)
    if ba.approval_status != "Pending Manager Approval":
        frappe.throw(_(f"Bank Account must be in 'Pending Manager Approval' status. Current status: '{ba.approval_status}'."))

    ba.approval_status = "Pending Accounts Verification"
    ba.flags.ignore_permissions = True
    ba.flags.from_bank_account_workflow = True
    ba.save()

    note = f" Comments: {comments}" if comments else ""
    ba.add_comment(
        "Comment",
        f"Approved by Manager ({frappe.session.user}) and forwarded to Accounts Verification.{note}"
    )

    return {
        "status": "success",
        "message": "Bank Account approved by Manager and forwarded to Accounts Verification.",
        "approval_status": ba.approval_status
    }


@frappe.whitelist()
def approve_bank_account_by_assistant_manager(bank_account_name: str, comments: Optional[str] = None) -> Dict[str, Any]:
    """
    Step 2: Assistant Admin Manager reviews bank account and forwards to Admin Manager.
    Transitions status to 'Pending Admin Manager'.
    """
    if not bank_account_name or not frappe.db.exists("Bank Account", bank_account_name):
        frappe.throw(_(f"Bank Account '{bank_account_name}' not found."))

    roles = get_current_user_roles()
    if not (is_system_manager() or any(r in roles for r in ["Assistant Admin Manager", "Admin L1 Approver", "Admin Manager"])):
        frappe.throw(_("Access Denied: Only Assistant Admin Manager or Admin Manager can approve this stage."))

    ba = frappe.get_doc("Bank Account", bank_account_name)
    if ba.approval_status != "Pending Assistant Admin Manager":
        frappe.throw(_(f"Bank Account must be in 'Pending Assistant Admin Manager' status. Current status: '{ba.approval_status}'."))

    ba.approval_status = "Pending Admin Manager"
    ba.assistant_admin_manager_approved_by = frappe.session.user
    ba.assistant_admin_manager_approved_on = now_datetime()
    ba.flags.ignore_permissions = True
    ba.flags.from_bank_account_workflow = True
    ba.save()

    note = f" Comments: {comments}" if comments else ""
    ba.add_comment(
        "Comment",
        f"Assistant Admin Manager review completed by {frappe.session.user}. Status transitioned to Pending Admin Manager.{note}"
    )

    try:
        from ap_automation.services.notification_service import notify_bank_account_stage_transition
        notify_bank_account_stage_transition(ba.name, "Pending Assistant Admin Manager", "Pending Admin Manager")
    except Exception as e:
        frappe.log_error(f"Bank account review notification error: {e}")

    return {
        "status": "success",
        "message": f"Bank Account #{ba.name} recommended and forwarded to Admin Manager.",
        "approval_status": ba.approval_status
    }


@frappe.whitelist()
def approve_bank_account_by_admin_manager(bank_account_name: str, comments: Optional[str] = None) -> Dict[str, Any]:
    """
    Step 3: Admin Manager approves vendor bank details and forwards to Accounts team.
    Transitions status to 'Pending Accounts Verification'.
    """
    if not bank_account_name or not frappe.db.exists("Bank Account", bank_account_name):
        frappe.throw(_(f"Bank Account '{bank_account_name}' not found."))

    roles = get_current_user_roles()
    if not (is_system_manager() or any(r in roles for r in ["Admin Manager", "Admin L2 Approver", "AP Director"])):
        frappe.throw(_("Access Denied: Only Admin Manager or Director can approve this stage."))

    ba = frappe.get_doc("Bank Account", bank_account_name)
    if ba.approval_status != "Pending Admin Manager":
        frappe.throw(_(f"Bank Account must be in 'Pending Admin Manager' status. Current status: '{ba.approval_status}'."))

    ba.approval_status = "Pending Accounts Verification"
    ba.admin_manager_approved_by = frappe.session.user
    ba.admin_manager_approved_on = now_datetime()
    ba.flags.ignore_permissions = True
    ba.flags.from_bank_account_workflow = True
    ba.save()

    note = f" Comments: {comments}" if comments else ""
    ba.add_comment(
        "Comment",
        f"Admin Manager approval granted by {frappe.session.user}. Status transitioned to Pending Accounts Verification.{note}"
    )

    try:
        from ap_automation.services.notification_service import notify_bank_account_stage_transition
        notify_bank_account_stage_transition(ba.name, "Pending Admin Manager", "Pending Accounts Verification")
    except Exception as e:
        frappe.log_error(f"Bank account admin approval notification error: {e}")

    return {
        "status": "success",
        "message": f"Bank Account #{ba.name} approved and forwarded to Accounts team for verification.",
        "approval_status": ba.approval_status
    }


@frappe.whitelist()
def verify_and_activate_bank_account(bank_account_name: str, comments: Optional[str] = None) -> Dict[str, Any]:
    """
    Step 4: Accounts team performs penny drop / master verification and activates account.
    Transitions status to 'Approved / Active'.
    """
    if not bank_account_name or not frappe.db.exists("Bank Account", bank_account_name):
        frappe.throw(_(f"Bank Account '{bank_account_name}' not found."))

    roles = get_current_user_roles()
    if not (is_system_manager() or any(r in roles for r in ["Accounts User", "Accounts Manager", "Accounts Director", "Accounts L1 Auditor", "Payment Releaser"])):
        frappe.throw(_("Access Denied: Only Accounts team members can activate verified bank accounts."))

    ba = frappe.get_doc("Bank Account", bank_account_name)
    if ba.approval_status != "Pending Accounts Verification":
        frappe.throw(_(f"Bank Account must be in 'Pending Accounts Verification' status. Current status: '{ba.approval_status}'."))

    ba.approval_status = "Approved / Active"
    ba.is_active = 1
    ba.accounts_verified_by = frappe.session.user
    ba.accounts_verified_on = now_datetime()
    ba.flags.ignore_permissions = True
    ba.flags.from_bank_account_workflow = True
    ba.save()

    note = f" Comments: {comments}" if comments else ""
    ba.add_comment(
        "Comment",
        f"Bank account verified and activated by Accounts ({frappe.session.user}). Account is now active for disbursements.{note}"
    )

    try:
        from ap_automation.services.notification_service import notify_bank_account_activated
        notify_bank_account_activated(ba.name)
    except Exception as e:
        frappe.log_error(f"Bank account activation notification error: {e}")

    return {
        "status": "success",
        "message": f"Bank Account #{ba.name} verified and activated successfully.",
        "approval_status": ba.approval_status
    }


@frappe.whitelist()
def reject_bank_account(bank_account_name: str, reason: str) -> Dict[str, Any]:
    """
    Allows authorized reviewers or Accounts to reject bank account with specific reason.
    Transitions status to 'Rejected'.
    """
    if not bank_account_name or not frappe.db.exists("Bank Account", bank_account_name):
        frappe.throw(_(f"Bank Account '{bank_account_name}' not found."))

    roles = get_current_user_roles()
    allowed_reject_roles = {
        "Assistant Admin Manager",
        "Admin L1 Approver",
        "Admin Manager",
        "Admin L2 Approver",
        "AP Director",
        "Accounts User",
        "Accounts Manager",
        "Accounts Director",
        "Accounts L1 Auditor",
        "Payment Releaser",
    }
    if not (is_system_manager() or any(r in allowed_reject_roles for r in roles)):
        frappe.throw(_("Access Denied: Only authorized Admin reviewers or Accounts team members can reject bank accounts."))

    if not reason or len(reason.strip()) < 10:
        frappe.throw(_("A specific rejection reason (minimum 10 characters) is required."))

    ba = frappe.get_doc("Bank Account", bank_account_name)
    prev_status = ba.approval_status or "Draft"
    ba.approval_status = "Rejected"
    ba.rejection_reason = reason.strip()
    ba.flags.ignore_permissions = True
    ba.flags.from_bank_account_workflow = True
    ba.save()

    ba.add_comment(
        "Comment",
        f"Bank account rejected by {frappe.session.user}. Reason: {reason.strip()}."
    )

    try:
        from ap_automation.services.notification_service import notify_bank_account_rejected
        notify_bank_account_rejected(ba.name, reason.strip())
    except Exception as e:
        frappe.log_error(f"Bank account rejection notification error: {e}")

    return {
        "status": "success",
        "message": f"Bank Account #{ba.name} marked as Rejected.",
        "approval_status": ba.approval_status
    }



def validate_bank_account_status_transition(doc, method=None):
    """Prevent manual edits to approval_status outside the workflow API."""
    if doc.is_new():
        doc.approval_status = "Draft"
        return
    if doc.has_value_changed("approval_status") and not doc.flags.get("from_bank_account_workflow"):
        frappe.throw(_("Vendor Bank Account Approval Status cannot be changed manually. Please use the workflow action buttons."))
