"""
AP Director Dual-Signoff Escalation Service (PRD Section 3 & 12)
Enforces:
1. Dual-signoff gate for vendor claims > INR 2,00,000 (INR 2 Lakhs).
2. Accounts L2 escalation to 'Pending Director Signoff'.
3. Dedicated Director sign-off and rejection endpoints for Executive Directors.
4. Immutable audit trail recording before payment release.
"""
from typing import Any, Dict, List, Optional, Tuple, Union
import frappe
from ap_automation.exceptions import APSecurityError, APValidationError

DIRECTOR_TIER_THRESHOLD = 200000.00


def evaluate_vendor_approval_workflow(claim_doc) -> str:
    """
    Evaluates if claim requires AP Director approval.
    """
    net = float(getattr(claim_doc, "net_payable_amount", 0.0) or 0.0)
    if net > DIRECTOR_TIER_THRESHOLD:
        return "Pending Director Approval"
    return "Approved for Payment"


def approve_accounts_l2(claim_name: str, accounts_user: str) -> Dict[str, Any]:
    """
    Accounts L2 approval handler.
    Checks 3-way match status and routes > INR 2L claims to AP Director.
    """
    if not frappe.db.exists("Vendor Invoice Claim", claim_name):
        raise APValidationError(f"Vendor Invoice Claim '{claim_name}' not found.")

    claim = frappe.get_doc("Vendor Invoice Claim", claim_name)

    # 3-Way Match Gate
    disallowed_match_statuses = [
        "Quantity Mismatch Flagged",
        "Price Mismatch Flagged",
        "Missing GRN Flagged"
    ]
    if claim.match_status in disallowed_match_statuses:
        raise APValidationError(
            f"Cannot Approve Claim #{claim_name}: 3-Way Match Discrepancy Active ({claim.match_status}). "
            f"Details: {claim.match_variance_details}"
        )

    next_status = evaluate_vendor_approval_workflow(claim)
    claim.status = next_status

    if next_status in ("Pending Director Signoff", "Pending Director Approval"):
        claim.workflow_state = "Escalated to AP Director (> INR 2L)"
        director_id = frappe.db.get_value("Has Role", {"role": ["in", ["AP Director", "Accounts Director"]], "parenttype": "User"}, "parent")
        if not director_id or not frappe.db.get_value("User", director_id, "enabled"):
            director_id = "Administrator"
        claim.designated_approver = director_id
        comment = f"Claim amount (INR {claim.net_payable_amount:,.2f}) exceeds INR 2,00,000 threshold. Escalated to AP Director."
    else:
        claim.workflow_state = "Approved for Thursday Payment Batch"
        claim.designated_approver = None
        comment = f"Claim amount (INR {claim.net_payable_amount:,.2f}) approved for payment release."

    claim.append("approval_trail", {
        "approver": accounts_user,
        "action": "APPROVED",
        "role": "Accounts Manager",
        "timestamp": frappe.utils.now_datetime(),
        "comments": comment
    })
    claim.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "claim": claim.name,
        "new_status": claim.status,
        "workflow_state": claim.workflow_state
    }


def approve_director_tier(
    claim_name: str,
    director_user: str,
    comments: Optional[str] = None
) -> Dict[str, Any]:
    """
    AP Director sign-off handler for claims > INR 2 Lakhs.
    """
    roles = frappe.get_roles(director_user)
    if "AP Director" not in roles and "Accounts Director" not in roles and "System Manager" not in roles:
        raise APSecurityError(
            f"Unauthorized: User '{director_user}' lacks 'AP Director' privileges required "
            "to sanction claims exceeding INR 2 Lakhs."
        )

    if not frappe.db.exists("Vendor Invoice Claim", claim_name):
        raise APValidationError(f"Vendor Invoice Claim '{claim_name}' not found.")

    claim = frappe.get_doc("Vendor Invoice Claim", claim_name)
    if claim.status not in ("Pending Director Signoff", "Pending Director Approval"):
        raise APValidationError(
            f"Invalid State: Claim #{claim_name} is currently in '{claim.status}', not 'Pending Director Signoff'."
        )

    claim.status = "Approved for Payment"
    claim.workflow_state = "Approved by AP Director"
    claim.designated_approver = None

    claim.append("approval_trail", {
        "approver": director_user,
        "action": "APPROVED",
        "role": "AP Director",
        "timestamp": frappe.utils.now_datetime(),
        "comments": comments or "Sanctioned for IDFC disbursement by AP Director."
    })
    claim.save(ignore_permissions=True)
    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "claim": claim.name,
        "new_status": claim.status,
        "workflow_state": claim.workflow_state
    }


@frappe.whitelist()
def sanction_accounts_director(
    voucher_doctype: str,
    voucher_name: str,
    director_user: Optional[str] = None,
    comments: Optional[str] = None
) -> Dict[str, Any]:
    """
    Whitelisted endpoint for Accounts Director sanctioning vouchers.
    Supports sanctioning directly from 'L1 Verified' or 'Submitted' (when Accounts L1 is absent).
    """
    from ap_automation.services import notification_service
    user = director_user or frappe.session.user
    roles = frappe.get_roles(user)
    if "AP Director" not in roles and "Accounts Director" not in roles and "System Manager" not in roles:
        raise APSecurityError(
            f"Unauthorized: User '{user}' lacks 'Accounts Director' privileges."
        )

    if not frappe.db.exists(voucher_doctype, voucher_name):
        raise APValidationError(f"{voucher_doctype} '{voucher_name}' not found.")

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    prior_status = doc.status
    doc.status = "Approved for Payment"
    doc.workflow_state = "Approved for Thursday Payment Batch"

    level_label = "Direct Director Sanction (L1 Bypassed)" if prior_status == "Submitted" else "Director Sanction (L2)"
    auto_comment = "Directly sanctioned by Accounts Director (Accounts L1 audit bypassed due to absence)." if prior_status == "Submitted" else "Sanctioned for IDFC corporate payout release."

    doc.append("approval_trail", {
        "level_number": 4,
        "level_name": level_label,
        "action_taken_by": user,
        "action": "APPROVED",
        "action_timestamp": frappe.utils.now_datetime(),
        "remarks": comments or auto_comment
    })
    doc.save(ignore_permissions=True)
    frappe.db.commit()

    # Trigger notifications
    try:
        notification_service.notify_on_director_sanction_approved(doc.doctype, doc.name)
        frappe.db.commit()
    except Exception as e:
        frappe.log_error(f"Failed to send director approval notification for {voucher_name}: {str(e)}")

    return {
        "status": "SUCCESS",
        "voucher_name": doc.name,
        "new_status": doc.status,
        "workflow_state": doc.workflow_state,
        "message": f"Voucher #{doc.name} successfully sanctioned for payment release."
    }


@frappe.whitelist()
def reject_accounts_director(
    voucher_doctype: str,
    voucher_name: str,
    director_user: Optional[str] = None,
    reason: Optional[str] = None,
    return_to: str = "Accounts L1"
) -> Dict[str, Any]:
    """
    Whitelisted endpoint for Accounts Director (Accounts Director) rejecting / returning a voucher.
    """
    from ap_automation.services import notification_service
    user = director_user or frappe.session.user
    roles = frappe.get_roles(user)
    if "AP Director" not in roles and "Accounts Director" not in roles and "System Manager" not in roles:
        raise APSecurityError(
            f"Unauthorized: User '{user}' lacks 'Accounts Director' privileges."
        )

    if not reason or not str(reason).strip():
        raise APValidationError("A valid reason is required for Director Rejection.")

    if not frappe.db.exists(voucher_doctype, voucher_name):
        raise APValidationError(f"{voucher_doctype} '{voucher_name}' not found.")

    doc = frappe.get_doc(voucher_doctype, voucher_name)

    if return_to == "Accounts L1":
        doc.status = "Submitted"
        doc.workflow_state = "Returned to Accounts L1 by Accounts Director"
    elif return_to == "Admin L2":
        doc.status = "Pending Admin L2"
        doc.workflow_state = "Returned to Admin L2 by Accounts Director"
    elif return_to == "Admin L1":
        doc.status = "Pending Admin L1"
        doc.workflow_state = "Returned to Admin L1 by Accounts Director"
    else:
        doc.status = "Rejected"
        doc.workflow_state = "Returned to Reception by Accounts Director"

    doc.append("approval_trail", {
        "level_number": 4,
        "level_name": f"Director Rejection (Returned to {return_to})",
        "action_taken_by": user,
        "action": "REJECTED",
        "action_timestamp": frappe.utils.now_datetime(),
        "remarks": f"Returned by Accounts Director: {str(reason).strip()}"
    })
    doc.save(ignore_permissions=True)
    frappe.db.commit()

    # Trigger email to Accounts L1 and Admin
    try:
        notification_service.notify_on_director_rejection(
            voucher_doctype=doc.doctype,
            voucher_name=doc.name,
            reason=str(reason).strip(),
            director_user=user,
            return_to=return_to
        )
        frappe.db.commit()
    except Exception as e:
        frappe.log_error(f"Failed to send director rejection notification for {voucher_name}: {str(e)}")

    return {
        "status": "SUCCESS",
        "voucher_name": doc.name,
        "new_status": doc.status,
        "workflow_state": doc.workflow_state,
        "message": f"Voucher returned to {return_to} by Accounts Director."
    }
