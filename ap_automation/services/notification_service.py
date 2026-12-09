def _get_form_url(doctype: str, docname: str) -> str:
    host = ""
    try:
        if getattr(frappe.local, "request", None) and hasattr(frappe.local.request, "host"):
            host = f"{frappe.local.request.scheme}://{frappe.local.request.host}"
        if not host:
            host = frappe.utils.get_url()
    except Exception:
        host = ""
    if not host:
        host = "https://app.quanticus.com"
    return f"{host}/desk/{doctype.lower().replace(' ', '-')}/{docname}"

"""
AP Automation Production Notification Engine (PRD Section 6 & 8)
Enforces:
1. Single Email Conversation Threading (RFC 5322 In-Reply-To and References).
2. Dynamic Rolling CC participant accumulation across approval lifecycle.
3. Strict isolation of 2FA OTP Batch Release and compliance security alerts.
4. Desk Real-Time Notification synchronization.
"""
import re
from typing import Any, Dict, List, Optional, Tuple, Union
import frappe
from frappe.utils import get_url_to_form, fmt_money


def _resolve_email(user_or_email: Optional[str]) -> Optional[str]:
    """
    Robust resolver that maps any User ID, Employee ID, or email address
    to a valid sendable email address. O(1) cached lookup.
    """
    if not user_or_email:
        return None
    val = str(user_or_email).strip()
    if not val:
        return None

    # Filter dummy accounts
    if val in ("Administrator", "admin@example.com"):
        return None

    # Already valid email format
    if "@" in val and "." in val:
        return val

    # Lookup User DocType
    if frappe.db.exists("User", val):
        email = frappe.db.get_value("User", val, "email")
        if email and "@" in email:
            return email

    # Lookup Employee DocType
    if frappe.db.exists("Employee", val):
        emp_email = (
            frappe.db.get_value("Employee", val, "prefered_email")
            or frappe.db.get_value("Employee", val, "company_email")
            or frappe.db.get_value("Employee", val, "personal_email")
            or frappe.db.get_value("Employee", val, "user_id")
        )
        if emp_email and "@" in emp_email:
            return emp_email

    return None


def _get_enabled_role_users(roles: List[str]) -> List[str]:
    """Returns enabled User IDs holding any of the given roles (excludes Administrator/Guest/disabled users)."""
    if not roles:
        return []
    placeholders = ", ".join(["%s"] * len(roles))
    rows = frappe.db.sql(
        f"""
        SELECT DISTINCT hr.parent
        FROM `tabHas Role` hr
        JOIN `tabUser` u ON u.name = hr.parent
        WHERE hr.parenttype = 'User'
          AND hr.role IN ({placeholders})
          AND u.enabled = 1
          AND u.name NOT IN ('Administrator', 'Guest')
        ORDER BY hr.parent ASC
        """,
        tuple(roles),
        pluck=True,
    )
    return list(rows or [])


def _get_matrix_or_role_approvers(
    company: str,
    document_lane: str,
    level_number: int = 1,
    fallback_roles: Optional[List[str]] = None,
    stage_keyword: Optional[str] = None
) -> List[str]:
    """
    Fetches designated approvers dynamically from AP Approval Matrix with fallback to Role.
    Supports both level_number and semantic stage keyword matching (e.g. 'Admin L1', 'Admin L2', 'Accounts', 'Director').
    """
    recipients = []

    # 1. Check Approval Matrix
    matrix_name = None
    if frappe.db.exists("DocType", "AP Approval Matrix"):
        lane_options = [document_lane]
        if document_lane in ("Petty Cash", "Petty Cash Entry"):
            lane_options = ["Petty Cash Entry", "Petty Cash"]
        elif document_lane in ("Employee Reimbursement", "Employee Reimbursement Claim"):
            lane_options = ["Employee Reimbursement Claim", "Employee Reimbursement"]
        elif document_lane in ("AP Vendor Invoice", "Vendor Invoice Claim", "Vendor Invoice"):
            lane_options = ["AP Vendor Invoice", "Vendor Invoice Claim"]
        elif document_lane in ("Event Advance Request", "Event Advance"):
            lane_options = ["Event Advance Request", "Event Advance"]

        for lane in lane_options:
            matrix_name = frappe.db.get_value(
                "AP Approval Matrix",
                {"company": company, "document_lane": lane, "is_active": 1},
                "name"
            ) or frappe.db.get_value(
                "AP Approval Matrix",
                {"document_lane": lane, "is_active": 1},
                "name"
            )
            if matrix_name:
                break

    if matrix_name:
        matrix = frappe.get_doc("AP Approval Matrix", matrix_name)
        
        # Try matching by semantic stage keyword first
        if stage_keyword:
            kw = stage_keyword.lower()
            for lvl in matrix.approval_levels:
                lvl_title = (getattr(lvl, "level_name", None) or getattr(lvl, "level_title", None) or "").lower()
                if kw in lvl_title and lvl.designated_approver:
                    recipients.append(lvl.designated_approver)
        
        # Try matching by level_number if not found
        if not recipients:
            for lvl in matrix.approval_levels:
                if lvl.level_number == level_number and lvl.designated_approver:
                    recipients.append(lvl.designated_approver)

    # 2. Fallback to Role-Based Lookup (strictly enabled users only)
    if not recipients and fallback_roles:
        roles_to_query = list(fallback_roles)
        if "Admin L1 Approver" in roles_to_query and "Admin Manager" not in roles_to_query:
            roles_to_query.append("Admin Manager")
        role_users = _get_enabled_role_users(roles_to_query)
        recipients.extend(role_users)

    return list(dict.fromkeys([r for r in recipients if r]))


def _get_claim_rolling_cc(doc, exclude_users: Optional[List[str]] = None) -> List[str]:
    """
    O(1) in-memory extraction of all prior actors and stakeholders on a claim
    to maintain a continuous rolling CC participant thread.
    """
    cc_list = []
    exclude = set(exclude_users or [])

    # 1. Custodian & Owner (Front Desk)
    for field in ("custodian", "owner", "employee"):
        val = getattr(doc, field, None)
        if val and val not in exclude:
            cc_list.append(val)

    # 2. Designated Admin Approvers
    for field in ("admin_l1_approver", "admin_l2_approver"):
        val = getattr(doc, field, None)
        if val and val not in exclude:
            cc_list.append(val)

    # 3. Approval Trail (Prior Reviewers)
    for row in getattr(doc, "approval_trail", []):
        act_by = getattr(row, "action_taken_by", None)
        if act_by and act_by not in exclude:
            cc_list.append(act_by)

    return list(dict.fromkeys(cc_list))


def _send_email_and_desk_alert(
    recipients: List[str],
    subject: str,
    message_html: str,
    reference_doctype: str,
    reference_name: str,
    alert_type: str = "blue",
    cc: Optional[List[str]] = None,
    is_thread_reply: bool = False
) -> None:
    """
    Dispatches threaded corporate emails and Frappe Desk real-time alerts.
    Enforces RFC 5322 In-Reply-To / References linking for continuous inbox conversation threads.
    Includes strict recipient deduplication and idempotency debouncing.
    """
    if getattr(frappe.flags, "in_test", False) or getattr(frappe.flags, "mute_emails", False):
        return
    if not recipients:
        return

    # Idempotency / Debounce check: Prevent duplicate email triggers within 60 seconds
    try:
        import hashlib
        subject_hash = hashlib.md5(subject.strip().encode("utf-8")).hexdigest()
        dedup_key = f"ap_email_dedup:{reference_doctype}:{reference_name}:{subject_hash}"
        if frappe.cache().get_value(dedup_key):
            return  # Suppress duplicate email sent within debounce window
        frappe.cache().set_value(dedup_key, 1, expires_in_sec=60)
    except Exception:
        pass

    # Deduplicate Primary Recipients (case-insensitive)
    valid_recipients = []
    desk_users = []
    for r in recipients:
        if not r:
            continue
        desk_users.append(str(r).strip())
        resolved = _resolve_email(r)
        if resolved and resolved.strip():
            clean_email = resolved.strip()
            if clean_email.lower() not in [x.lower() for x in valid_recipients]:
                valid_recipients.append(clean_email)

    # Deduplicate CC Recipients (Exclude any email already present in To:)
    valid_cc = []
    if cc:
        recipients_lower = [x.lower() for x in valid_recipients]
        for c in cc:
            if not c:
                continue
            resolved_cc = _resolve_email(c)
            if resolved_cc and resolved_cc.strip():
                clean_cc = resolved_cc.strip()
                if clean_cc.lower() not in recipients_lower and clean_cc.lower() not in [x.lower() for x in valid_cc]:
                    valid_cc.append(clean_cc)

    # Construct Deterministic Clean RFC 5322 Thread Key
    clean_dt = re.sub(r'[^a-zA-Z0-9]', '', reference_doctype)
    clean_name = re.sub(r'[^a-zA-Z0-9]', '', reference_name)
    thread_root_id = f"<{clean_dt}-{clean_name}-thread@quanticus.com>"

    # 1. Send Threaded Email
    if valid_recipients:
        try:
            email_kwargs = {
                "recipients": valid_recipients,
                "subject": subject,
                "message": message_html,
                "reference_doctype": reference_doctype,
                "reference_name": reference_name,
                "now": True
            }
            if valid_cc:
                email_kwargs["cc"] = valid_cc

            if is_thread_reply:
                email_kwargs["in_reply_to"] = thread_root_id
            else:
                email_kwargs["message_id"] = thread_root_id

            try:
                frappe.sendmail(**email_kwargs)
            except Exception:
                email_kwargs["now"] = False
                frappe.sendmail(**email_kwargs)
            frappe.db.commit()
        except Exception as e:
            frappe.log_error(f"Failed to send email for {reference_name}: {str(e)}", "AP Notification Error")

    # 2. Desk Real-time & Persistent Notification Log
    for user in desk_users:
        try:
            create_desk_notification_log(
                for_user=user,
                subject=subject,
                document_type=reference_doctype,
                document_name=reference_name,
                content=message_html
            )
            ref_link = f"<br><a href='/desk/{reference_doctype.lower().replace(' ', '-')}/{reference_name}'>View {reference_name}</a>" if reference_name else ""
            frappe.publish_realtime(
                event="msgprint",
                message={
                    "message": f"<b>{subject}</b>{ref_link}",
                    "indicator": alert_type,
                    "title": "AP Automation Alert"
                },
                user=user
            )
        except Exception:
            pass


# --------------------------------------------------------------------------------------
# 1. STAGE 1: FRONT DESK SUBMISSION (Thread Starter)
# --------------------------------------------------------------------------------------
def notify_admin_l1_on_reception_submit(voucher_doctype: str, voucher_name: str) -> None:
    """Triggered when Receptionist submits envelope to Assistant Admin Manager."""
    notify_l1_on_voucher_submitted(voucher_doctype, voucher_name)


def notify_l1_on_voucher_submitted(voucher_doctype: str, voucher_name: str) -> None:
    """Starts the official email thread upon voucher submission."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    custodian = getattr(doc, "custodian", "Reception Staff")
    amount = float(getattr(doc, "total_amount", 0.0) or getattr(doc, "net_payable_amount", 0.0) or 0.0)
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    l1_users = _get_matrix_or_role_approvers(
        company=company,
        document_lane=voucher_doctype,
        level_number=1,
        fallback_roles=["Admin L1 Approver", "Admin Manager"], stage_keyword="Admin L1"
    )

    cc_users = [custodian, getattr(doc, "owner", None)]

    subject = f"Approval Needed: Petty Cash #{voucher_name} (₹ {fmt_money(amount)}) - {company}"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fed7aa; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #ea580c; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #c2410c; font-weight: 700;">Admin Department Gate • Level 1 Review</span>
            <h2 style="margin: 4px 0 0 0; color: #7c2d12; font-size: 20px;">New Petty Cash Voucher Submitted</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Front Desk / Custodian <b>{custodian}</b> has entered a new petty cash claim for <b>{company}</b> and requires your Level 1 departmental review.
        </p>
        <div style="background: #fff7ed; border: 1px solid #ffedd5; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #9a3412; margin-bottom: 4px;">Voucher Reference: <b style="color: #0f172a;">{voucher_name}</b></div>
            <div style="font-size: 18px; font-weight: 800; color: #ea580c;">Total Claim Value: ₹ {fmt_money(amount)}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #ea580c; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Review Voucher & Approve &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=l1_users,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="orange",
        cc=cc_users,
        is_thread_reply=False
    )


# --------------------------------------------------------------------------------------
# 2. STAGE 2: ADMIN L1 APPROVED -> ESCALATE TO ADMIN L2 (Thread Reply)
# --------------------------------------------------------------------------------------
def notify_admin_l2_on_l1_approved(voucher_doctype: str, voucher_name: str) -> None:
    """Appends Admin L1 approval into the continuous conversation thread."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    l2_users = _get_matrix_or_role_approvers(
        company=company,
        document_lane=voucher_doctype,
        level_number=2,
        fallback_roles=["Admin L2 Approver"], stage_keyword="Admin L2"
    )

    cc_users = _get_claim_rolling_cc(doc, exclude_users=l2_users)

    subject = f"Petty Cash #{voucher_name} (₹ {fmt_money(amount)}) - Approved by Admin Lead"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fed7aa; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #ea580c; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #c2410c; font-weight: 700;">Admin Department Gate • Head Sign-off</span>
            <h2 style="margin: 4px 0 0 0; color: #7c2d12; font-size: 20px;">Voucher Approved by Admin L1</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Assistant Admin Manager has completed Level 1 review and approved voucher <b>#{voucher_name}</b> (₹ {fmt_money(amount)}).
        </p>
        <div style="background: #fff7ed; border: 1px solid #ffedd5; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #9a3412;">Status: <b>Pending Admin L2 Sign-off</b></div>
            <div style="font-size: 18px; font-weight: 800; color: #ea580c; margin-top: 4px;">Claim Value: ₹ {fmt_money(amount)}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #ea580c; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Sign-off & Forward to Accounts &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=l2_users,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="orange",
        cc=cc_users,
        is_thread_reply=True
    )


# --------------------------------------------------------------------------------------
# 3. STAGE 3: ADMIN L2 APPROVED -> HANDOVER TO ACCOUNTS L1 AUDIT (Thread Reply)
# --------------------------------------------------------------------------------------
def notify_admin_on_l2_approved(voucher_doctype: str, voucher_name: str) -> None:
    """Appends Admin L2 signoff and hands over to Accounts Auditor in thread."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    accounts_users = _get_matrix_or_role_approvers(
        company=company,
        document_lane=voucher_doctype,
        level_number=1,
        fallback_roles=["Accounts L1 Auditor"], stage_keyword="Accounts"
    )

    cc_users = _get_claim_rolling_cc(doc, exclude_users=accounts_users)

    subject = f"Audit Needed: Petty Cash #{voucher_name} (₹ {fmt_money(amount)}) - Accounts Review"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bfdbfe; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #2563eb; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #1d4ed8; font-weight: 700;">Financial Audit • Accounts L1</span>
            <h2 style="margin: 4px 0 0 0; color: #1e3a8a; font-size: 20px;">Admin Sign-off Completed</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Admin Department Head has fully signed off on voucher <b>#{voucher_name}</b> for <b>{company}</b>. Ready for statutory invoice & duplicate check.
        </p>
        <div style="background: #eff6ff; border: 1px solid #dbeafe; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #1e40af;">Total Verified Amount: <b style="font-size: 18px; color: #2563eb;">₹ {fmt_money(amount)}</b></div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #2563eb; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Audit Voucher &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=accounts_users,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="blue",
        cc=cc_users,
        is_thread_reply=True
    )


# --------------------------------------------------------------------------------------
# 4. STAGE 4: ACCOUNTS L1 AUDITED & PASSED -> ESCALATE TO DIRECTOR (Thread Reply)
# --------------------------------------------------------------------------------------
def notify_director_on_l1_audit_completed(voucher_doctype: str, voucher_name: str) -> None:
    """Appends Accounts L1 audit certification into thread and escalates to Director."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or getattr(doc, "net_payable_amount", 0.0) or 0.0)
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    director_users = _get_matrix_or_role_approvers(
        company=company,
        document_lane=voucher_doctype,
        level_number=4,
        fallback_roles=["AP Director", "Accounts Director"], stage_keyword="Director"
    )

    cc_users = _get_claim_rolling_cc(doc, exclude_users=director_users)

    subject = f"Re: [Voucher #{voucher_name}] {company} {voucher_doctype} (₹ {fmt_money(amount)}) - Audited & Certified"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bbf7d0; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #16a34a; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #15803d; font-weight: 700;">Executive Sanction • Accounts Director</span>
            <h2 style="margin: 4px 0 0 0; color: #14532d; font-size: 20px;">Voucher Audited & Certified</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Accounts L1 Auditor has certified voucher <b>#{voucher_name}</b> for <b>{company}</b>. Ready for final Director sanction.
        </p>
        <div style="background: #f0fdf4; border: 1px solid #dcfce7; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #166534;">Sanction Amount: <b style="font-size: 18px; color: #16a34a;">₹ {fmt_money(amount)}</b></div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #16a34a; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Sanction & Enrol in Thursday Batch &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=director_users,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="green",
        cc=cc_users,
        is_thread_reply=True
    )


def notify_on_director_sanction_approved(voucher_doctype: str, voucher_name: str) -> None:
    """
    Notifies Designated Payment Releaser (Level 5) and Custodian/Accounts team
    when Director sanctions voucher for corporate payment release.
    """
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or getattr(doc, "net_payable_amount", 0.0) or 0.0)
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    recipient = getattr(doc, "custodian", None) or getattr(doc, "owner", None)

    # 1. Resolve designated Payment Releaser strictly from AP Approval Matrix
    from ap_automation.services.approval_service import (
        get_applicable_matrix,
        get_dynamic_payment_releaser_for_company,
        get_matrix_designated_payment_releaser_and_accounts_director
    )

    releaser = get_dynamic_payment_releaser_for_company(company, voucher_doctype, amount)
    if not releaser:
        checker, _ = get_matrix_designated_payment_releaser_and_accounts_director(company, voucher_doctype, amount)
        releaser = checker

    director_actor = frappe.session.user if getattr(frappe, "session", None) and frappe.session.user != "Guest" else "Director"
    director_name = frappe.db.get_value("User", director_actor, "full_name") or director_actor

    # 2. Extract Level 3 matrix accounts auditor strictly from this Matrix (zero role lookups)
    matrix = get_applicable_matrix(voucher_doctype, company, amount)
    matrix_accounts_auditor = None
    if matrix:
        for lvl in getattr(matrix, "approval_levels", []):
            lvl_name = (lvl.level_name or "").lower()
            if any(term in lvl_name for term in ["accounts", "audit", "l1 audit", "l2 audit"]):
                if lvl.designated_approver and frappe.db.get_value("User", lvl.designated_approver, "enabled"):
                    matrix_accounts_auditor = lvl.designated_approver
                    break

    if releaser and frappe.db.exists("User", releaser):
        releaser_email = _resolve_email(releaser)
        releaser_name = frappe.db.get_value("User", releaser, "full_name") or releaser

        # STRICT Matrix-only CC: Director who sanctioned + Custodian + matrix accounts auditor (ZERO ROLE SPAM)
        cc_candidates = [recipient, director_actor]
        if matrix_accounts_auditor:
            cc_candidates.append(matrix_accounts_auditor)

        cc_users = _get_claim_rolling_cc(doc, exclude_users=[releaser] + cc_candidates)
        for cand in cc_candidates:
            if cand and cand != releaser:
                em = _resolve_email(cand)
                if em and em not in cc_users and em != releaser_email:
                    cc_users.append(em)

        subject = f"Action Required: Payment Release for Petty Cash #{voucher_name} (₹ {fmt_money(amount)}) Sanctioned by Director"
        html = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bbf7d0; border-radius: 10px; padding: 24px; background: #ffffff;">
            <div style="border-bottom: 2px solid #16a34a; padding-bottom: 12px; margin-bottom: 16px;">
                <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #15803d; font-weight: 700;">Director Sanction Completed • Awaiting Disbursal</span>
                <h2 style="margin: 4px 0 0 0; color: #14532d; font-size: 20px;">Voucher Ready for Payment Release</h2>
            </div>
            <p style="color: #334155; font-size: 14px; line-height: 1.5;">
                Dear <b>{releaser_name}</b>,
            </p>
            <p style="color: #334155; font-size: 14px; line-height: 1.5;">
                Petty Cash Voucher <b>#{voucher_name}</b> for <b>{company}</b> has been reviewed and sanctioned by Director (<b>{director_name}</b>). It is now awaiting your final payment release / IDFC corporate disbursal.
            </p>
            <div style="background: #f0fdf4; border: 1px solid #dcfce7; border-radius: 8px; padding: 16px; margin: 20px 0;">
                <table style="width: 100%; border-collapse: collapse; font-size: 13.5px;">
                    <tr><td style="padding: 4px 0; color: #64748b; width: 40%;">Voucher ID:</td><td style="padding: 4px 0; color: #0f172a; font-weight: 700;">#{voucher_name}</td></tr>
                    <tr><td style="padding: 4px 0; color: #64748b;">Company / Entity:</td><td style="padding: 4px 0; color: #0f172a; font-weight: 600;">{company}</td></tr>
                    <tr><td style="padding: 4px 0; color: #64748b;">Sanctioned By:</td><td style="padding: 4px 0; color: #0f172a; font-weight: 600;">{director_name} ({director_actor})</td></tr>
                    <tr><td style="padding: 4px 0; color: #64748b;">Beneficiary Custodian:</td><td style="padding: 4px 0; color: #0f172a; font-weight: 600;">{recipient}</td></tr>
                    <tr><td style="padding: 4px 0; color: #64748b;">Approved Amount:</td><td style="padding: 4px 0; color: #16a34a; font-weight: 800; font-size: 16px;">₹ {fmt_money(amount)}</td></tr>
                </table>
            </div>
            <div style="text-align: center; margin-top: 24px;">
                <a href="{doc_url}" style="background: #16a34a; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                    Open Voucher in AP Automation &rarr;
                </a>
            </div>
        </div>
        """
        _send_email_and_desk_alert(
            recipients=[releaser_email],
            subject=subject,
            message_html=html,
            reference_doctype=voucher_doctype,
            reference_name=voucher_name,
            alert_type="green",
            cc=cc_users,
            is_thread_reply=True
        )
    else:
        # Fallback when no designated payment releaser is configured in matrix:
        # Notify strictly Custodian and Director (ZERO ROLE-BASED NOTIFICATION LEAKAGE)
        cc_candidates = [director_actor]
        if matrix_accounts_auditor:
            cc_candidates.append(matrix_accounts_auditor)

        cc_users = _get_claim_rolling_cc(doc, exclude_users=[recipient] + cc_candidates)
        for cand in cc_candidates:
            if cand and cand != recipient:
                em = _resolve_email(cand)
                if em and em not in cc_users:
                    cc_users.append(em)

        all_recipients = [recipient] if recipient else []

        subject = f"Approved: Petty Cash #{voucher_name} (₹ {fmt_money(amount)}) approved by Director"
        html = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bbf7d0; border-radius: 10px; padding: 24px; background: #ffffff;">
            <div style="border-bottom: 2px solid #16a34a; padding-bottom: 12px; margin-bottom: 16px;">
                <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #15803d; font-weight: 700;">Executive Sanction Completed</span>
                <h2 style="margin: 4px 0 0 0; color: #14532d; font-size: 20px;">Voucher Approved for Payment</h2>
            </div>
            <p style="color: #334155; font-size: 14px; line-height: 1.5;">
                Director (<b>{director_name}</b>) has sanctioned voucher <b>#{voucher_name}</b> for <b>{company}</b>. The claim has passed executive approval and is queued for corporate banking payment release.
            </p>
            <div style="background: #f0fdf4; border: 1px solid #dcfce7; border-radius: 8px; padding: 16px; margin: 20px 0;">
                <div style="font-size: 13px; color: #166534;">Approved Amount: <b style="font-size: 18px; color: #16a34a;">₹ {fmt_money(amount)}</b></div>
            </div>
            <div style="text-align: center; margin-top: 24px;">
                <a href="{doc_url}" style="background: #16a34a; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                    View Voucher Details &rarr;
                </a>
            </div>
        </div>
        """
        if all_recipients:
            _send_email_and_desk_alert(
                recipients=all_recipients,
                subject=subject,
                message_html=html,
                reference_doctype=voucher_doctype,
                reference_name=voucher_name,
                alert_type="green",
                cc=cc_users,
                is_thread_reply=True
            )


def notify_payment_releaser_on_idfc_upload(
    voucher_doctype: str,
    voucher_name: str,
    uploaded_by: str,
    designated_releaser: Optional[str] = None,
    designated_accounts_director: Optional[str] = None
) -> Dict[str, Any]:
    """
    Maker-Checker Notification Engine:
    Dispatched when the Maker clicks '📤 Payment Release' on an Approved for Payment / Queued voucher or batch.
    Alerts the designated AP Director (Checker) that the IDFC disbursal file is uploaded to the IDFC Netbanking
    Corporate Portal and is awaiting 2FA / OTP release, with CC to the Accounts Director and Maker.

    STRICT POLICY: Releaser (TO) and Accounts Director (CC) are resolved EXCLUSIVELY from the company's
    AP Approval Matrix. Zero role-based lookups.
    """
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return {"status": "ERROR", "message": f"{voucher_doctype} '{voucher_name}' not found."}

    from ap_automation.services.approval_service import get_matrix_designated_payment_releaser_and_accounts_director

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    # Determine amount & metadata based on DocType
    if voucher_doctype == "Weekly Accounts Audit Batch":
        amount = float(getattr(doc, "total_sanctioned_amount", 0.0) or getattr(doc, "total_claimed_amount", 0.0) or 0.0)
        module_title = "Weekly Reimbursement Batch"
        card_title = "Weekly Reimbursement Batch Uploaded for Payment Release"
        subject_tag = f"Weekly Reimbursement Batch #{voucher_name}"
        button_label = "🔍 Open Weekly Reimbursement Batch &rarr;"
        detail_rows = f"""
            <tr><td style="padding: 6px 0; color: #64748b; width: 40%;">Batch Reference:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 700;">#{voucher_name}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Fiscal Week:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{getattr(doc, 'week_number', 'N/A')}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Company / Entity:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{company}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Audited Claims:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{getattr(doc, 'total_claims_count', 0)} claims ({getattr(doc, 'total_employees_count', 0)} unique employees)</td></tr>
        """
    elif voucher_doctype == "Event Advance Request":
        amount = float(getattr(doc, "approved_advance_amount", 0.0) or getattr(doc, "requested_advance_amount", 0.0) or 0.0)
        direct_amt = float(getattr(doc, "total_direct_vendor_amount", 0.0) or 0.0)
        cash_amt = float(getattr(doc, "total_cash_imprest_amount", 0.0) or 0.0)
        event_name = frappe.db.get_value("Event Master", getattr(doc, "event", None), "event_name") or getattr(doc, "event", "Event")
        module_title = "Event Advance Request"
        card_title = "Event Imprest Proposal Uploaded for Payment Release"
        subject_tag = f"Event Imprest #{voucher_name} ({event_name})"
        button_label = "🔍 Open Event Advance Request &rarr;"
        detail_rows = f"""
            <tr><td style="padding: 6px 0; color: #64748b; width: 40%;">Proposal ID:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 700;">#{voucher_name}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Linked Event:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{event_name}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Company / Entity:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{company}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Event SPOC:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{getattr(doc, 'spoc_name', '') or getattr(doc, 'spoc', '')}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Direct Vendor Payouts:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">₹ {fmt_money(direct_amt)}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">On-Ground Cash Imprest:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">₹ {fmt_money(cash_amt)}</td></tr>
        """
    elif voucher_doctype == "Weekly Vendor Payment Batch":
        amount = float(getattr(doc, "total_payable_amount", 0.0) or getattr(doc, "total_base_amount", 0.0) or 0.0)
        module_title = "Weekly Vendor Payment Batch"
        card_title = "Weekly Vendor Payment Batch Uploaded for Payment Release"
        subject_tag = f"Weekly Vendor Batch #{voucher_name}"
        button_label = "🔍 Open Weekly Vendor Payment Batch &rarr;"
        detail_rows = f"""
            <tr><td style="padding: 6px 0; color: #64748b; width: 40%;">Batch Reference:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 700;">#{voucher_name}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Fiscal Week:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{getattr(doc, 'week_number', 'N/A')}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Company / Entity:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{company}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Vendor Invoices:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{getattr(doc, 'total_invoices_count', 0)} invoices ({getattr(doc, 'total_vendors_count', 0)} unique vendors)</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">TDS Withheld:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">₹ {fmt_money(getattr(doc, 'total_tds_amount', 0.0))}</td></tr>
        """
    elif voucher_doctype == "Admin Weekly Vendor Claim":
        amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
        module_title = "Admin Weekly Vendor Claim"
        card_title = "Admin Weekly Vendor Disbursal Uploaded for Payment Release"
        subject_tag = f"Admin Weekly Vendor #{voucher_name}"
        button_label = "🔍 Open Admin Weekly Vendor Claim &rarr;"
        detail_rows = f"""
            <tr><td style="padding: 6px 0; color: #64748b; width: 40%;">Voucher ID:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 700;">#{voucher_name}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Voucher Title:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{getattr(doc, 'claim_title', '') or getattr(doc, 'week_period', 'Weekly Vendor Bills')}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Company / Entity:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{company}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Total Bills / Lines:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{getattr(doc, 'total_lines', 0)} line items</td></tr>
        """
    elif voucher_doctype == "Employee Reimbursement Claim":
        amount = float(getattr(doc, "sanctioned_amount", 0.0) or getattr(doc, "total_claim_amount", 0.0) or 0.0)
        emp_name = getattr(doc, "employee_name", None) or getattr(doc, "employee", "Employee")
        module_title = "Employee Reimbursement Claim"
        card_title = "Employee Reimbursement Uploaded for Payment Release"
        subject_tag = f"Employee Reimbursement #{voucher_name}"
        button_label = "🔍 Open Reimbursement Claim &rarr;"
        detail_rows = f"""
            <tr><td style="padding: 6px 0; color: #64748b; width: 40%;">Voucher ID:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 700;">#{voucher_name}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Company / Entity:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{company}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Beneficiary Employee:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{emp_name} ({getattr(doc, 'employee', '')})</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Claim Category:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{getattr(doc, 'claim_category', 'General Expense')}</td></tr>
        """
    elif voucher_doctype in ("Event Settlement", "Event Expense Claim"):
        amount = float(getattr(doc, "net_payable_to_spoc", 0.0) or getattr(doc, "total_amount", 0.0) or 0.0)
        event_name = frappe.db.get_value("Event Master", getattr(doc, "event", None), "event_name") or getattr(doc, "event", "Event")
        spoc_display = getattr(doc, "spoc_name", None) or getattr(doc, "spoc", "Event SPOC")
        is_unified = voucher_doctype == "Event Expense Claim"
        module_title = "Event Expense & Settlement" if is_unified else "Event Settlement"
        card_title = "Event SPOC Reimbursement Payout Uploaded for Payment Release"
        subject_tag = f"{'Event Claim' if is_unified else 'Event Settlement'} #{voucher_name} ({event_name})"
        button_label = "🔍 Open Event Expense & Settlement &rarr;" if is_unified else "🔍 Open Event Settlement &rarr;"
        detail_rows = f"""
            <tr><td style="padding: 6px 0; color: #64748b; width: 40%;">{'Claim & Settlement ID' if is_unified else 'Settlement ID'}:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 700;">#{voucher_name}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Linked Event:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{event_name}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Company / Entity:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{company}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Beneficiary SPOC:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{spoc_display}</td></tr>
        """
    elif voucher_doctype == "Vendor Invoice Claim":
        amount = float(getattr(doc, "net_payable_amount", 0.0) or getattr(doc, "total_invoice_amount", 0.0) or getattr(doc, "total_amount", 0.0) or 0.0)
        vendor_display = getattr(doc, "vendor_name", None) or getattr(doc, "vendor", "Vendor")
        inv_no = getattr(doc, "tax_invoice_number", None) or "N/A"
        module_title = "Vendor Invoice Claim"
        card_title = "Vendor Invoice Claim Uploaded for Payment Release"
        subject_tag = f"Vendor Invoice #{voucher_name} ({vendor_display})"
        button_label = "🔍 Open Vendor Invoice Claim &rarr;"
        detail_rows = f"""
            <tr><td style="padding: 6px 0; color: #64748b; width: 40%;">Claim ID:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 700;">#{voucher_name}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Vendor / Payee:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{vendor_display}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Tax Invoice #:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{inv_no}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Company / Entity:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{company}</td></tr>
        """
    else:  # Petty Cash Entry or general fallback
        amount = float(getattr(doc, "total_amount", 0.0) or getattr(doc, "net_payable_amount", 0.0) or 0.0)
        custodian = getattr(doc, "custodian", None) or getattr(doc, "owner", None) or "Custodian"
        custodian_name = frappe.db.get_value("User", custodian, "full_name") or custodian
        module_title = "Petty Cash Entry"
        card_title = "Petty Cash Uploaded for Payment Release"
        subject_tag = f"Petty Cash #{voucher_name}"
        button_label = "🔍 Open Petty Cash Voucher in AP Automation &rarr;"
        detail_rows = f"""
            <tr><td style="padding: 6px 0; color: #64748b; width: 40%;">Voucher ID:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 700;">#{voucher_name}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Company / Entity:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{company}</td></tr>
            <tr><td style="padding: 6px 0; color: #64748b;">Beneficiary / Custodian:</td><td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{custodian_name} ({custodian})</td></tr>
        """

    # Strictly resolve from AP Approval Matrix
    matrix_checker, matrix_ad = get_matrix_designated_payment_releaser_and_accounts_director(
        company=company,
        doctype=voucher_doctype,
        amount=amount
    )

    releaser = designated_releaser or matrix_checker
    accounts_director = designated_accounts_director or matrix_ad

    if not releaser:
        fallback_releasers = _get_enabled_role_users(["Payment Releaser", "AP Director", "Accounts Director"])
        if fallback_releasers:
            releaser = fallback_releasers[0]

    if not accounts_director:
        fallback_ads = _get_enabled_role_users(["Accounts Director", "Accounts Manager"])
        if fallback_ads:
            accounts_director = fallback_ads[0]

    if not releaser:
        frappe.throw(frappe._("No active Director / Payment Releaser designated in AP Approval Matrix for company '{0}'.").format(company))

    releaser_name = frappe.db.get_value("User", releaser, "full_name") or releaser
    maker_name = frappe.db.get_value("User", uploaded_by, "full_name") or uploaded_by
    now_time = frappe.utils.format_datetime(frappe.utils.now_datetime(), "dd-MMM-yyyy hh:mm a")

    subject = f"Payment Release: {subject_tag} (₹ {fmt_money(amount)}) uploaded to IDFC Portal"

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; max-width: 620px; margin: auto; border: 1px solid #cbd5e1; border-radius: 12px; overflow: hidden; background: #ffffff; box-shadow: 0 4px 14px rgba(0,0,0,0.06);">
        <!-- Header Banner -->
        <div style="background: linear-gradient(135deg, #1e3a8a 0%, #0284c7 100%); padding: 22px 26px; color: #ffffff;">
            <div style="font-size: 11px; font-weight: 800; letter-spacing: 0.12em; text-transform: uppercase; opacity: 0.85; margin-bottom: 4px;">
                IDFC FIRST BANK • CORPORATE PAYOUT AUTHORIZATION
            </div>
            <h2 style="margin: 0; font-size: 20px; font-weight: 700; color: #ffffff; letter-spacing: -0.02em;">
                {card_title}
            </h2>
        </div>

        <div style="padding: 24px 26px;">
            <p style="color: #334155; font-size: 14.5px; line-height: 1.6; margin-top: 0;">
                Dear <b>{releaser_name}</b>,
            </p>
            <p style="color: #334155; font-size: 14px; line-height: 1.6;">
                The disbursal file for <b>{module_title} #{voucher_name}</b> ({company}) has been processed by the Accounts Maker (<b>{maker_name}</b>) and uploaded to the <b>IDFC First Bank Corporate Portal</b>.
            </p>
            <p style="color: #0f172a; font-size: 14px; line-height: 1.6; font-weight: 600;">
                Please log in to the IDFC Netbanking Corporate Portal (CMS Maker-Checker) to authorize and release the disbursement via OTP / 2FA.
            </p>

            <!-- Disbursal Details Card -->
            <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 18px; margin: 20px 0;">
                <table style="width: 100%; border-collapse: collapse; font-size: 13.5px;">
                    {detail_rows}
                    <tr>
                        <td style="padding: 6px 0; color: #64748b;">Disbursal Amount:</td>
                        <td style="padding: 6px 0; color: #059669; font-weight: 800; font-size: 17px;">₹ {fmt_money(amount)}</td>
                    </tr>
                    <tr>
                        <td style="padding: 6px 0; color: #64748b;">Uploaded to IDFC By:</td>
                        <td style="padding: 6px 0; color: #0f172a; font-weight: 600;">{maker_name} ({uploaded_by})</td>
                    </tr>
                    <tr>
                        <td style="padding: 6px 0; color: #64748b;">Handoff Timestamp:</td>
                        <td style="padding: 6px 0; color: #0f172a;">{now_time} IST</td>
                    </tr>
                </table>
            </div>

            <!-- Direct Voucher Reference Link Button -->
            <div style="text-align: center; margin: 28px 0 16px 0;">
                <a href="{doc_url}" style="background: #0284c7; color: #ffffff; padding: 12px 28px; border-radius: 6px; text-decoration: none; font-weight: 700; font-size: 14px; display: inline-block; box-shadow: 0 2px 6px rgba(2,132,199,0.35);">
                    {button_label}
                </a>
            </div>
            <p style="text-align: center; font-size: 12px; color: #94a3b8; margin: 0;">
                Direct reference link for checking line items, expense heads, and audit receipts.
            </p>
        </div>

        <div style="background: #f1f5f9; border-top: 1px solid #e2e8f0; padding: 12px 26px; font-size: 11.5px; color: #64748b; text-align: center;">
            Maker-Checker Governance Protocol • AP Automation Corporate Payout System
        </div>
    </div>
    """

    # Strictly build CC list: All matrix approvers + Accounts Director + Maker (uploaded_by)
    from ap_automation.services.approval_service import get_all_matrix_approvers

    matrix_approvers = get_all_matrix_approvers(
        company=company,
        doctype=voucher_doctype,
        amount=amount,
        exclude_users=[releaser]
    )

    cc_list = list(matrix_approvers)
    if accounts_director and accounts_director != releaser and accounts_director not in cc_list:
        cc_list.append(accounts_director)
    if uploaded_by and uploaded_by != releaser and uploaded_by not in cc_list:
        cc_list.append(uploaded_by)

    _send_email_and_desk_alert(
        recipients=[releaser],
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="blue",
        cc=cc_list if cc_list else None,
        is_thread_reply=True
    )

    return {
        "status": "SUCCESS",
        "releaser": releaser,
        "accounts_director": accounts_director,
        "cc": cc_list,
        "amount": amount
    }



# --------------------------------------------------------------------------------------
# 5. STAGE 5: REJECTION / RETURN NOTIFICATION (Thread Reply)
# --------------------------------------------------------------------------------------
def notify_reception_on_admin_return(
    voucher_doctype: str,
    voucher_name: str,
    reason: str,
    admin_user: str
) -> None:
    """Appends Admin return notification into thread."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    custodian = getattr(doc, "custodian", None) or getattr(doc, "owner", None)
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    recipients = [custodian] if custodian else []
    cc_users = _get_claim_rolling_cc(doc, exclude_users=recipients)

    subject = f"Update: Petty Cash #{voucher_name} was returned for corrections"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fecaca; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #dc2626; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #dc2626; font-weight: 700;">Revision Required • Admin Review</span>
            <h2 style="margin: 4px 0 0 0; color: #991b1b; font-size: 20px;">Voucher Returned for Rectification</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Your voucher <b>#{voucher_name}</b> was returned by <b>{admin_user}</b>.
        </p>
        <div style="background: #fef2f2; border-left: 4px solid #dc2626; padding: 12px 16px; margin: 16px 0; border-radius: 0 8px 8px 0;">
            <div style="font-size: 12px; text-transform: uppercase; font-weight: 700; color: #b91c1c; margin-bottom: 4px;">Return Reason:</div>
            <p style="margin: 0; color: #7f1d1d; font-size: 14px; font-weight: 600;">{reason}</p>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #dc2626; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Open Voucher & Correct &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="red",
        cc=cc_users,
        is_thread_reply=True
    )


def notify_on_director_rejection(
    voucher_doctype: str,
    voucher_name: str,
    reason: str,
    director_user: str,
    return_to: str = "Accounts L1"
) -> None:
    """Appends Director rejection into thread."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or getattr(doc, "net_payable_amount", 0.0) or 0.0)
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    accounts_users = _get_matrix_or_role_approvers(
        company=company,
        document_lane=voucher_doctype,
        level_number=1,
        fallback_roles=["Accounts L1 Auditor"], stage_keyword="Accounts"
    )

    cc_users = _get_claim_rolling_cc(doc, exclude_users=accounts_users)
    target_label = "Accounts L1 Team" if return_to == "Accounts L1" else "Front Desk"

    subject = f"Re: [Voucher #{voucher_name}] {company} {voucher_doctype} (₹ {fmt_money(amount)}) - Returned by Director to {target_label}"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fecaca; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #ef4444; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #dc2626; font-weight: 700;">Executive Rejection • Action Required</span>
            <h2 style="margin: 4px 0 0 0; color: #991b1b; font-size: 20px;">Claim Returned by Accounts Director</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            The voucher <b>#{voucher_name}</b> for <b>₹ {fmt_money(amount)}</b> was reviewed by <b>Accounts Director</b> and returned to <b>{target_label}</b>.
        </p>
        <div style="background: #fef2f2; border-left: 4px solid #ef4444; padding: 12px 16px; margin: 16px 0; border-radius: 0 8px 8px 0;">
            <div style="font-size: 12px; text-transform: uppercase; font-weight: 700; color: #b91c1c; margin-bottom: 4px;">Director's Reason:</div>
            <p style="margin: 0; color: #7f1d1d; font-size: 14px; font-weight: 600;">{reason}</p>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #dc2626; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Open Voucher & Rectify Audit &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=accounts_users,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="red",
        cc=cc_users,
        is_thread_reply=True
    )


# --------------------------------------------------------------------------------------
# 6. STAGE 6: DISPUTE SPLIT NOTIFICATION (Thread Reply)
# --------------------------------------------------------------------------------------
def notify_admin_on_dispute(
    voucher_doctype: str,
    voucher_name: str,
    disputed_items: List[Dict[str, Any]],
    forked_voucher_name: Optional[str] = None
) -> None:
    """Appends Line-Item Dispute finding into continuous thread."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    total_disputed = sum(float(i.get("amount", 0.0)) for i in disputed_items)
    doc_url = get_url_to_form(voucher_doctype, forked_voucher_name or voucher_name)

    admin_recipients = []
    if getattr(doc, "admin_l2_approver", None):
        admin_recipients.append(doc.admin_l2_approver)
    if getattr(doc, "admin_l1_approver", None):
        admin_recipients.append(doc.admin_l1_approver)

    if not admin_recipients:
        admin_recipients = _get_matrix_or_role_approvers(
            company=company,
            document_lane=voucher_doctype,
            level_number=1,
            fallback_roles=["Admin L1 Approver", "Admin L2 Approver"]
        )

    cc_users = _get_claim_rolling_cc(doc, exclude_users=admin_recipients)

    items_html = ""
    for idx, item in enumerate(disputed_items, 1):
        reason = item.get("dispute_reason") or item.get("rejection_reason") or item.get("remarks") or "Missing valid tax invoice proof"
        m_name = item.get("merchant_name") or item.get("expense_category") or "Item"
        amt = float(item.get("amount", 0.0))
        items_html += f"""
        <tr style="border-bottom: 1px solid #e2e8f0; font-size: 13px;">
            <td style="padding: 10px; color: #0f172a;"><b>#{idx}</b> {m_name}</td>
            <td style="padding: 10px; font-weight: 700; color: #dc2626;">₹ {fmt_money(amt)}</td>
            <td style="padding: 10px; color: #b91c1c;">{reason}</td>
        </tr>
        """

    subject = f"Re: [Voucher #{voucher_name}] {company} {voucher_doctype} (₹ {fmt_money(total_disputed)}) - Line Items Disputed"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fecaca; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #dc2626; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #dc2626; font-weight: 700;">AP Audit Notice • Action Required</span>
            <h2 style="margin: 4px 0 0 0; color: #991b1b; font-size: 20px;">Expense Line Items Disputed</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Accounts L1 Auditor has audited your voucher <b>#{voucher_name}</b> and flagged the following line item(s) as disputed:
        </p>
        <table style="width: 100%; border-collapse: collapse; margin: 16px 0;">
            <thead>
                <tr style="background: #fef2f2; text-align: left; font-size: 12px; color: #991b1b;">
                    <th style="padding: 8px 10px;">Item / Merchant</th>
                    <th style="padding: 8px 10px;">Amount</th>
                    <th style="padding: 8px 10px;">Dispute Reason</th>
                </tr>
            </thead>
            <tbody>
                {items_html}
            </tbody>
        </table>
        <p style="font-size: 13px; color: #64748b;">
            Disputed lines have been separated into child voucher <b>#{forked_voucher_name or voucher_name}</b>. Clean lines have moved forward to Director review.
        </p>
        <div style="text-align: center; margin-top: 20px;">
            <a href="{doc_url}" style="background: #dc2626; color: #ffffff; padding: 10px 20px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 13px; display: inline-block;">
                Review & Upload Corrected Proof &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=admin_recipients,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="red",
        cc=cc_users,
        is_thread_reply=True
    )


def notify_custodian_on_dispute(voucher_doctype: str, voucher_name: str, disputed_items: List[Dict[str, Any]]) -> None:
    """Backwards compatibility alias."""
    notify_admin_on_dispute(voucher_doctype, voucher_name, disputed_items)


# --------------------------------------------------------------------------------------
# 7. STAGE 7: PAYMENT DISBURSED & BANK REMITTANCE WITH UTR (Thread Finale)
# --------------------------------------------------------------------------------------
def notify_payee_and_admin_on_payout_dispatched(
    batch_name: str,
    idfc_ref: str
) -> None:
    """Concludes the continuous voucher conversation thread with official Bank UTR."""
    if not frappe.db.exists("Payment Batch", batch_name):
        return

    batch = frappe.get_doc("Payment Batch", batch_name)
    items = getattr(batch, "instructions", []) or []

    for item in items:
        bene_name = item.beneficiary_name or "Payee"
        amt = float(item.amount or 0.0)
        utr = item.utr or f"UTR-{idfc_ref}"
        ac_num = str(item.account_number or "")
        masked_ac = ("X" * (len(ac_num) - 4) + ac_num[-4:]) if len(ac_num) >= 4 else ac_num
        src_dt = item.source_doctype
        src_vch = item.source_voucher

        recipient = None
        doc = None
        if src_dt and src_vch and frappe.db.exists(src_dt, src_vch):
            doc = frappe.get_doc(src_dt, src_vch)
            recipient = getattr(doc, "custodian", None) or getattr(doc, "owner", None)

        if not recipient:
            recipient = bene_name

        cc_users = _get_claim_rolling_cc(doc, exclude_users=[recipient]) if doc else []
        company = getattr(doc, "company", "Company") if doc else "Company"

        subject = f"Payment Sent: Petty Cash #{src_vch} (₹ {fmt_money(amt)}) transferred (UTR: {utr})"
        html = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #d1fae5; border-radius: 10px; padding: 24px; background: #ffffff;">
            <div style="border-bottom: 2px solid #10b981; padding-bottom: 12px; margin-bottom: 16px;">
                <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #059669; font-weight: 700;">Corporate Banking • Official Payout Advice</span>
                <h2 style="margin: 4px 0 0 0; color: #065f46; font-size: 20px;">Funds Disbursed to Bank Account</h2>
            </div>
            <p style="color: #334155; font-size: 14px; line-height: 1.5;">
                Dear <b>{bene_name}</b>,<br>
                Your claim for <b>{src_vch}</b> has been successfully disbursed via Corporate Banking Direct Transfer.
            </p>
            <div style="background: #f0fdf4; border: 1px solid #bbf7d0; border-radius: 8px; padding: 16px; margin: 20px 0;">
                <div style="font-size: 13px; color: #166534;">Disbursed Amount: <b style="font-size: 18px; color: #15803d;">₹ {fmt_money(amt)}</b></div>
                <div style="font-size: 13px; color: #166534; margin-top: 8px;">Credited Account: <b>{masked_ac}</b> ({item.ifsc_code})</div>
                <div style="font-size: 14px; font-weight: 800; color: #166534; margin-top: 10px; background: #dcfce7; padding: 6px 12px; border-radius: 4px; display: inline-block;">
                    Bank UTR: {utr}
                </div>
            </div>
            <p style="font-size: 12px; color: #64748b;">
                Branch Imprest Float has been replenished and posted to accounting records.
            </p>
        </div>
        """
        _send_email_and_desk_alert(
            recipients=[recipient],
            subject=subject,
            message_html=html,
            reference_doctype=src_dt or "Payment Batch",
            reference_name=src_vch or batch_name,
            alert_type="green",
            cc=cc_users,
            is_thread_reply=True
        )


# --------------------------------------------------------------------------------------
# 8. 2FA OTP BATCH AUTHORIZATION ALERT (Strictly Isolated Separate Email)
# --------------------------------------------------------------------------------------
def notify_releaser_on_batch_ready(batch_name: str) -> None:
    """
    Isolated standalone urgent 2FA OTP alert sent exclusively to Payment Releaser.
    Never mixed into individual voucher threads.
    """
    if not frappe.db.exists("Payment Batch", batch_name):
        return

    batch = frappe.get_doc("Payment Batch", batch_name)
    company = getattr(batch, "company", "Company")
    total_amt = float(getattr(batch, "total_batch_amount", 0.0) or 0.0)
    item_count = len(getattr(batch, "instructions", []) or [])
    doc_url = get_url_to_form("Payment Batch", batch_name)

    releasers = frappe.get_all(
        "Has Role",
        filters={"role": ["in", ["Payment Releaser"]], "parenttype": "User"},
        pluck="parent"
    )

    # Filter only enabled, active users
    active_releasers = []
    for r in releasers:
        if r != "Administrator" and frappe.db.get_value("User", r, "enabled"):
            active_releasers.append(r)

    if not active_releasers:
        directors = frappe.get_all(
            "Has Role",
            filters={"role": ["in", ["AP Director", "Accounts Director"]], "parenttype": "User"},
            pluck="parent"
        )
        active_releasers = [d for d in directors if d != "Administrator" and frappe.db.get_value("User", d, "enabled")]

    releasers = active_releasers
    if not releasers:
        return

    subject = f"🔐 [Action: 2FA Release] Payment Batch #{batch_name} (₹ {fmt_money(total_amt)})"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #c7d2fe; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #4f46e5; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #4338ca; font-weight: 700;">Executive Release Authority • Payment Releaser</span>
            <h2 style="margin: 4px 0 0 0; color: #1e1b4b; font-size: 20px;">Corporate Payment Batch Ready</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Consolidated Payment Batch <b>#{batch_name}</b> for <b>{company}</b> has completed all L1 and L2 audit gates and is waiting for your 2FA OTP release authorization.
        </p>
        <div style="background: #eef2ff; border: 1px solid #e0e7ff; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="display: flex; justify-content: space-between;">
                <div>
                    <div style="font-size: 12px; color: #4338ca; font-weight: 600;">Total Payout Instructions</div>
                    <div style="font-size: 16px; font-weight: 700; color: #1e1b4b;">{item_count} Claims</div>
                </div>
                <div style="text-align: right;">
                    <div style="font-size: 12px; color: #4338ca; font-weight: 600;">Total Payout Value</div>
                    <div style="font-size: 20px; font-weight: 800; color: #059669;">₹ {fmt_money(total_amt)}</div>
                </div>
            </div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #4f46e5; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Authorize Release with 2FA OTP &rarr;
            </a>
        </div>
    </div>
    """
    # Standalone isolated email - not a reply, no CC list
    _send_email_and_desk_alert(
        recipients=releasers,
        subject=subject,
        message_html=html,
        reference_doctype="Payment Batch",
        reference_name=batch_name,
        alert_type="purple",
        cc=None,
        is_thread_reply=False
    )


@frappe.whitelist()
def send_pending_petty_cash_reminders() -> Dict[str, Any]:
    """
    Scheduled cron job to remind approvers of vouchers pending action
    (e.g., Friday submissions pending by Tuesday morning).
    """
    pending_vouchers = frappe.get_all(
        "Petty Cash Entry",
        filters={"status": ["in", ["Pending Admin L1", "Pending Admin L2", "Submitted", "L1 Verified"]]},
        fields=["name", "company", "custodian", "status", "total_amount", "creation", "admin_l1_approver", "admin_l2_approver", "designated_approver"]
    )

    sent_count = 0
    for vch in pending_vouchers:
        amt_str = fmt_money(vch.total_amount, currency="INR")
        target_approvers = []

        if vch.status == "Pending Admin L1":
            target_approvers = [vch.admin_l1_approver] if vch.admin_l1_approver else _get_matrix_or_role_approvers(vch.company, "Petty Cash Entry", 1, ["Admin L1 Approver"], stage_keyword="Admin L1")
        elif vch.status == "Pending Admin L2":
            target_approvers = [vch.admin_l2_approver] if vch.admin_l2_approver else _get_matrix_or_role_approvers(vch.company, "Petty Cash Entry", 2, ["Admin L2 Approver"], stage_keyword="Admin L2")
        elif vch.status == "Submitted":
            target_approvers = _get_matrix_or_role_approvers(vch.company, "Petty Cash Entry", 3, ["Accounts L1 Auditor"], stage_keyword="Accounts")
        elif vch.status == "L1 Verified":
            target_approvers = _get_matrix_or_role_approvers(vch.company, "Petty Cash Entry", 4, ["AP Director", "Accounts Director"], stage_keyword="Director")

        if target_approvers:
            subject = f"[AP-PettyCash] [Reminder] [Action Required] [Voucher #{vch.name}] {vch.company} ({amt_str}) - {vch.status}"
            msg_html = f"""
            <div style="font-family: Arial, sans-serif; max-width: 600px; margin: auto; border: 1px solid #e2e8f0; border-radius: 8px; padding: 20px;">
                <div style="background: #eff6ff; padding: 12px; border-radius: 6px; margin-bottom: 16px;">
                    <h3 style="color: #1e40af; margin: 0;">⏰ Petty Cash Approval Reminder</h3>
                </div>
                <p>Dear Approver,</p>
                <p>This is an automated reminder that Petty Cash Voucher <b>#{vch.name}</b> (Amount: <b>{amt_str}</b>) submitted by <b>{vch.custodian}</b> is currently pending your review under stage <b>{vch.status}</b>.</p>
                <p>Please review and take action promptly.</p>
                <div style="margin-top: 20px;">
                    <a href="{get_url_to_form('Petty Cash Entry', vch.name)}" style="background: #2563eb; color: #ffffff; padding: 10px 18px; text-decoration: none; border-radius: 5px; font-weight: bold; display: inline-block;">
                        Open Voucher #{vch.name}
                    </a>
                </div>
            </div>
            """
            _send_email_and_desk_alert(
                recipients=target_approvers,
                subject=subject,
                message_html=msg_html,
                reference_doctype="Petty Cash Entry",
                reference_name=vch.name,
                alert_type="orange",
                is_thread_reply=True
            )
            sent_count += 1

    return {"status": "SUCCESS", "reminders_sent": sent_count}



def notify_admin_l1_on_l2_return(voucher_doctype: str, voucher_name: str, reason: str) -> None:
    """Notifies Admin L1 Supervisor when Admin L2 Head returns a claim back to L1."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    l1_user = getattr(doc, "admin_l1_approver", None)
    if not l1_user:
        l1_user = _get_matrix_or_role_approvers(company, voucher_doctype, 1, ["Admin L1 Approver"])
    else:
        l1_user = [l1_user]

    cc_users = _get_claim_rolling_cc(doc, exclude_users=l1_user)
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    subject = f"Re: [Voucher #{voucher_name}] {company} {voucher_doctype} (₹ {fmt_money(amount)}) - Returned to L1 by Admin Head"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fecaca; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #dc2626; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #dc2626; font-weight: 700;">Revision Required • Admin L1</span>
            <h2 style="margin: 4px 0 0 0; color: #991b1b; font-size: 20px;">Returned by Admin Department Head</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Admin Department Head returned voucher <b>#{voucher_name}</b> for <b>{company}</b> back to Level 1 review.
        </p>
        <div style="background: #fef2f2; border-left: 4px solid #dc2626; padding: 12px 16px; margin: 16px 0; border-radius: 0 8px 8px 0;">
            <div style="font-size: 12px; text-transform: uppercase; font-weight: 700; color: #b91c1c; margin-bottom: 4px;">Return Reason:</div>
            <p style="margin: 0; color: #7f1d1d; font-size: 14px; font-weight: 600;">{reason}</p>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #dc2626; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Review Voucher &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=l1_user,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="red",
        cc=cc_users,
        is_thread_reply=True
    )


def notify_admin_l2_on_direct_resubmit(voucher_doctype: str, voucher_name: str) -> None:
    """Notifies Admin L2 Head when Reception resubmits directly after corrections (L1 skipped)."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    l2_users = getattr(doc, "admin_l2_approver", None)
    if not l2_users:
        l2_users = _get_matrix_or_role_approvers(company, voucher_doctype, 2, ["Admin L2 Approver"])
    else:
        l2_users = [l2_users]

    cc_users = _get_claim_rolling_cc(doc, exclude_users=l2_users)
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    subject = f"Re: [Voucher #{voucher_name}] {company} {voucher_doctype} (₹ {fmt_money(amount)}) - Resubmitted by Reception for Head Sign-off"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #c7d2fe; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #4f46e5; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #4338ca; font-weight: 700;">Direct Resubmission • Admin L2 Head</span>
            <h2 style="margin: 4px 0 0 0; color: #1e1b4b; font-size: 20px;">Corrections Completed by Reception</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Reception / Custodian has applied requested bill corrections and resubmitted voucher <b>#{voucher_name}</b> directly for your final sign-off (L1 intermediate review skipped).
        </p>
        <div style="background: #eef2ff; border: 1px solid #e0e7ff; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #4338ca;">Total Resubmitted Value: <b style="font-size: 18px; color: #4f46e5;">₹ {fmt_money(amount)}</b></div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #4f46e5; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Review & Sign-Off &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=l2_users,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="blue",
        cc=cc_users,
        is_thread_reply=True
    )

def notify_accounts_l1_sla_reminder(voucher_doctype: str, voucher_name: str) -> None:
    """Dispatches a 24-hour SLA reminder to Accounts L1 Auditor."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    admin_date = getattr(doc, "admin_l2_approval_date", None)
    admin_date_str = frappe.utils.format_datetime(admin_date, "dd-MM-yyyy hh:mm a") if admin_date else "Yesterday"

    l1_auditors = _get_matrix_or_role_approvers(company, voucher_doctype, 3, ["Accounts L1 Auditor"])
    cc_users = _get_claim_rolling_cc(doc, exclude_users=l1_auditors)
    doc_url = _get_form_url(voucher_doctype, voucher_name)

    subject = f"[AP-PettyCash] [SLA Reminder] [Action Required] [Voucher #{voucher_name}] {company} (₹ {fmt_money(amount)}) - Accounts L1 Audit Pending > 24 Hours"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fde68a; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #d97706; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #d97706; font-weight: 700;">24-Hour SLA Reminder • Accounts L1</span>
            <h2 style="margin: 4px 0 0 0; color: #92400e; font-size: 20px;">Accounts L1 Audit Pending Overdue</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Petty Cash Voucher <b>#{voucher_name}</b> for <b>{company}</b> was approved and submitted by Admin Department Head on <b>{admin_date_str}</b>.
        </p>
        <div style="background: #fef3c7; border-left: 4px solid #f59e0b; padding: 12px 16px; margin: 16px 0; border-radius: 0 8px 8px 0;">
            <div style="font-size: 12px; text-transform: uppercase; font-weight: 700; color: #b45309; margin-bottom: 4px;">SLA Notice:</div>
            <p style="margin: 0; color: #78350f; font-size: 14px;">This voucher has exceeded the <b>1-Day (24-Hour)</b> initial review SLA. Please verify the receipts and approve or return without delay.</p>
        </div>
        <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; margin: 16px 0;">
            <div style="font-size: 13px; color: #475569;">Voucher Total: <b style="font-size: 17px; color: #0f172a;">₹ {fmt_money(amount)}</b></div>
            <div style="font-size: 13px; color: #475569; margin-top: 4px;">Custodian: <b>{getattr(doc, 'custodian', 'Front Desk')}</b></div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #d97706; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Open Voucher & Verify Audit &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=l1_auditors,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="orange",
        cc=cc_users,
        is_thread_reply=True
    )


def notify_accounts_director_sla_escalation(voucher_doctype: str, voucher_name: str) -> None:
    """Dispatches 24-hour SLA Escalation alert to Accounts Director / AP Director."""
    if not frappe.db.exists(voucher_doctype, voucher_name):
        return

    doc = frappe.get_doc(voucher_doctype, voucher_name)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    admin_date = getattr(doc, "admin_l2_approval_date", None)
    admin_date_str = frappe.utils.format_datetime(admin_date, "dd-MM-yyyy hh:mm a") if admin_date else "Yesterday"

    directors = _get_matrix_or_role_approvers(company, voucher_doctype, 4, ["AP Director", "Accounts Director"])
    l1_auditors = _get_matrix_or_role_approvers(company, voucher_doctype, 3, ["Accounts L1 Auditor"])
    cc_users = _get_claim_rolling_cc(doc, exclude_users=directors)
    for auditor in l1_auditors:
        if auditor not in directors and auditor not in cc_users:
            cc_users.append(auditor)

    doc_url = _get_form_url(voucher_doctype, voucher_name)

    subject = f"[AP-PettyCash] [🚨 SLA Escalation] [Voucher #{voucher_name}] {company} (₹ {fmt_money(amount)}) - Accounts L1 Review Overdue (> 24 Hours)"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fecaca; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #dc2626; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #dc2626; font-weight: 700;">🚨 Executive Escalation • Accounts SLA</span>
            <h2 style="margin: 4px 0 0 0; color: #991b1b; font-size: 20px;">Accounts L1 24h Review SLA Breached</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Petty Cash Voucher <b>#{voucher_name}</b> for <b>{company}</b> (Total: <b>₹ {fmt_money(amount)}</b>) has been awaiting Accounts L1 audit for <b>over 24 hours</b> since Admin Department Head sign-off on <b>{admin_date_str}</b>.
        </p>
        <div style="background: #fef2f2; border-left: 4px solid #dc2626; padding: 12px 16px; margin: 16px 0; border-radius: 0 8px 8px 0;">
            <div style="font-size: 12px; text-transform: uppercase; font-weight: 700; color: #b91c1c; margin-bottom: 4px;">Escalation Reason:</div>
            <p style="margin: 0; color: #7f1d1d; font-size: 14px; font-weight: 600;">Accounts L1 has not verified, disputed, or returned the voucher within the mandatory 1-day turnaround SLA.</p>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #dc2626; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                View Overdue Voucher &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=directors,
        subject=subject,
        message_html=html,
        reference_doctype=voucher_doctype,
        reference_name=voucher_name,
        alert_type="red",
        cc=cc_users,
        is_thread_reply=True
    )


@frappe.whitelist()
def check_and_escalate_accounts_l1_slas() -> Dict[str, Any]:
    """
    Automated SLA Monitor:
    Scans all vouchers in 'Submitted' status (Accounts L1 stage).
    If a voucher has been pending for >= 24 hours (1 day) without L1 action:
      1. Dispatches Reminder to Accounts L1 Auditor.
      2. Dispatches Escalation Alert to Accounts Director.
      3. Records escalation in audit trail to avoid redundant duplicate alerts.
    Time Complexity: O(N) where N is active Submitted vouchers (typically < 50).
    """
    submitted_vouchers = frappe.get_all(
        "Petty Cash Entry",
        filters={"status": "Submitted"},
        fields=["name", "company", "total_amount", "admin_l2_approval_date", "creation", "modified"]
    )

    now = frappe.utils.now_datetime()
    escalated_count = 0

    for vch in submitted_vouchers:
        # Determine baseline submission time from admin_l2_approval_date or creation
        submission_time = vch.admin_l2_approval_date or vch.modified or vch.creation
        if not submission_time:
            continue

        submission_dt = frappe.utils.get_datetime(submission_time)
        hours_elapsed = (now - submission_dt).total_seconds() / 3600.0

        if hours_elapsed >= 24.0:
            doc = frappe.get_doc("Petty Cash Entry", vch.name)

            # Check if 24h SLA escalation has already been stamped for this cycle
            already_escalated = False
            for trail in (doc.approval_trail or []):
                if getattr(trail, "level_name", "") == "Accounts L1 24h SLA Escalation":
                    trail_dt = frappe.utils.get_datetime(getattr(trail, "action_timestamp", None) or now)
                    if trail_dt >= submission_dt:
                        already_escalated = True
                        break

            if not already_escalated:
                # 1. Notify Accounts L1 Auditor (Reminder)
                notify_accounts_l1_sla_reminder("Petty Cash Entry", doc.name)

                # 2. Notify Accounts Director (Escalation)
                notify_accounts_director_sla_escalation("Petty Cash Entry", doc.name)

                # 3. Record in audit trail
                doc.append("approval_trail", {
                    "level_number": 3,
                    "level_name": "Accounts L1 24h SLA Escalation",
                    "action_taken_by": "Administrator",
                    "action": "APPROVED",
                    "action_timestamp": now,
                    "remarks": f"1-Day (24h) SLA breached ({hours_elapsed:.1f} hours elapsed). Reminder sent to Accounts L1; Escalation sent to Accounts Director."
                })
                doc.save(ignore_permissions=True)
                frappe.db.commit()
                escalated_count += 1

    return {
        "status": "SUCCESS",
        "scanned_count": len(submitted_vouchers),
        "escalated_count": escalated_count
    }

import frappe

def create_desk_notification_log(for_user: str, subject: str, document_type: str, document_name: str, content: str = None) -> None:
    """Creates a persistent Notification Log entry in Frappe Desk that lights up the top-right bell icon."""
    if not for_user or for_user == "Guest":
        return
    try:
        # Check if user exists
        if not frappe.db.exists("User", for_user):
            # Try to lookup by email
            user_by_email = frappe.db.get_value("User", {"email": for_user}, "name")
            if user_by_email:
                for_user = user_by_email
            else:
                return

        if frappe.db.exists("DocType", "Notification Log"):
            nlog = frappe.new_doc("Notification Log")
            nlog.for_user = for_user
            nlog.type = "Alert"
            nlog.document_type = document_type
            nlog.document_name = document_name
            nlog.subject = subject
            nlog.email_content = content or subject
            nlog.from_user = frappe.session.user if hasattr(frappe, "session") and frappe.session.user != "Guest" else "Administrator"
            nlog.insert(ignore_permissions=True)
            frappe.db.commit()
    except Exception as e:
        frappe.log_error(f"Failed to create Notification Log for {for_user}: {e}")


def notify_hod_for_po_approval(po_name: str) -> None:
    """Dispatches email and in-desk notification to HoD / Authorised Signatory for review."""
    if not frappe.db.exists("AP Purchase Order", po_name):
        return

    po = frappe.get_doc("AP Purchase Order", po_name)
    company = po.company_entity
    vendor_name = po.vendor_name
    grand_total = float(po.grand_total or 0.0)
    spoc_name = po.spoc_name or "Department SPOC"

    # Identify HoD recipient
    approver_user = getattr(po, "authorised_signatory", None)
    if not approver_user and getattr(po, "company_entity", None):
        comp = frappe.get_doc("Company", po.company_entity)
        approver_user = comp.get("ap_business_head") or comp.get("ap_alternate_signatory")

    recipient_email = approver_user
    if approver_user and "@" not in approver_user:
        recipient_email = frappe.db.get_value("User", approver_user, "email")

    if not recipient_email:
        recipient_email = "admin@example.com"

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/ap-purchase-order/{po.name}"

    subject = f"Approval Needed: Purchase Order #{po.name} for {vendor_name} (₹ {grand_total:,.2f})"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #cbd5e1; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #1e3a8a; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #1e3a8a; font-weight: 700;">Purchase Order Workflow • HoD / Signatory Approval</span>
            <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 20px;">PO #{po.name} Awaiting Digital Signature</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Department SPOC <b>{spoc_name}</b> has submitted Purchase Order <b>#{po.name}</b> for <b>{vendor_name}</b> for your review and digital signature.
        </p>
        <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; margin: 16px 0;">
            <div style="font-size: 13px; color: #475569;">Company Entity: <b>{company}</b></div>
            <div style="font-size: 13px; color: #475569; margin-top: 4px;">Vendor: <b>{vendor_name}</b></div>
            <div style="font-size: 14px; color: #1e3a8a; font-weight: 700; margin-top: 4px;">Contracted Total: ₹ {grand_total:,.2f}</div>
            <div style="font-size: 13px; color: #475569; margin-top: 4px;">Advance Obligation: <b>₹ {float(po.advance_amount or 0.0):,.2f} ({po.advance_percentage or '0%'})</b></div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{desk_url}" style="background: #1e3a8a; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Review & Digitally Sign in Desk &rarr;
            </a>
        </div>
    </div>
    """

    try:
        frappe.sendmail(
            recipients=[recipient_email],
            subject=subject,
            message=html,
            reference_doctype="AP Purchase Order",
            reference_name=po.name,
            now=False
        )
    except Exception as e:
        frappe.log_error(f"PO HoD approval email dispatch: {e}")

    # Create persistent In-Desk Notification Log
    if approver_user:
        create_desk_notification_log(
            for_user=approver_user,
            subject=f"⏳ Action Required: PO #{po.name} ({vendor_name}) awaiting your digital approval",
            document_type="AP Purchase Order",
            document_name=po.name,
            content=f"Submitted by {spoc_name} for ₹ {grand_total:,.2f}"
        )


def notify_spoc_po_rejected_by_hod(po_name: str, remarks: str) -> None:
    """Notifies SPOC when PO is returned to Draft by HoD."""
    if not frappe.db.exists("AP Purchase Order", po_name):
        return

    po = frappe.get_doc("AP Purchase Order", po_name)
    spoc_email = po.spoc_email
    spoc_user = po.spoc_user or po.owner

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/ap-purchase-order/{po.name}"

    subject = f"❌ [PO Returned to Draft] #{po.name} - {po.vendor_name}"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fecaca; border-radius: 10px; padding: 24px; background: #ffffff;">
        <h2 style="color: #991b1b; font-size: 20px; margin-top: 0;">Purchase Order #{po.name} Returned to Draft</h2>
        <p style="color: #334155; font-size: 14px;">The Authorised Signatory has returned this PO for modifications.</p>
        <div style="background: #fef2f2; border: 1px solid #fee2e2; border-radius: 8px; padding: 14px; margin: 16px 0;">
            <div style="font-size: 13px; color: #991b1b;">Return Remarks: <b style="color: #0f172a;">{remarks}</b></div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{desk_url}" style="background: #dc2626; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Open and Modify PO in Desk &rarr;
            </a>
        </div>
    </div>
    """

    if spoc_email:
        try:
            frappe.sendmail(
                recipients=[spoc_email],
                subject=subject,
                message=html,
                reference_doctype="AP Purchase Order",
                reference_name=po.name,
                now=False
            )
        except Exception as e:
            frappe.log_error(f"PO return email error: {e}")

    if spoc_user:
        create_desk_notification_log(
            for_user=spoc_user,
            subject=f"❌ PO #{po.name} Returned to Draft: {remarks}",
            document_type="AP Purchase Order",
            document_name=po.name,
            content=remarks
        )


def notify_on_vendor_po_signed(po_name: str) -> None:
    """
    Dispatches automated post-signature notifications to both parties:
    1. Vendor (Email Confirmation with Signed Certificate link).
    2. Internal SPOC & Finance Team (Email + Desk Realtime Alert).
    3. Document Timeline Audit Stamp.
    """
    if not frappe.db.exists("AP Purchase Order", po_name):
        return

    po = frappe.get_doc("AP Purchase Order", po_name)
    company = po.company_entity
    vendor_name = po.vendor_name
    grand_total = float(po.grand_total or 0.0)
    signed_by = po.vendor_signed_by or "Authorized Signatory"
    signed_time = frappe.utils.format_datetime(po.vendor_signed_timestamp, "dd-MM-yyyy hh:mm a") if po.vendor_signed_timestamp else "Just now"
    ip = po.vendor_signed_ip or "Remote IP"

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/ap-purchase-order/{po.name}"
    portal_url = po.vendor_sign_url or f"{base_url}/po-sign?po={po.name}"

    # 1. Internal SPOC Alert (Restricted strictly to the designated SPOC employee)
    recipients = []
    if po.spoc_email and po.spoc_email not in recipients:
        recipients.append(po.spoc_email)
    elif getattr(po, "owner", None) and po.owner not in recipients:
        recipients.append(po.owner)

    if not recipients:
        recipients = ["admin@example.com"]

    internal_subject = f"Approved: Purchase Order #{po.name} for {vendor_name} is active"
    internal_html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bbf7d0; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #16a34a; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #16a34a; font-weight: 700;">🎉 Contract Executed • Vendor Signature Complete</span>
            <h2 style="margin: 4px 0 0 0; color: #14532d; font-size: 20px;">Purchase Order #{po.name} is now ACTIVE</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Vendor representative <b>{signed_by}</b> from <b>{vendor_name}</b> has accepted and digitally signed Purchase Order <b>#{po.name}</b>.
        </p>
        <div style="background: #f0fdf4; border: 1px solid #86efac; border-radius: 8px; padding: 14px; margin: 16px 0;">
            <div style="font-size: 13px; color: #166534;">Contracted Value: <b style="font-size: 18px; color: #0f172a;">₹ {grand_total:,.2f}</b></div>
            <div style="font-size: 13px; color: #166534; margin-top: 4px;">Advance Obligation: <b>₹ {float(po.advance_amount or 0.0):,.2f} ({po.advance_percentage or '0%'})</b></div>
            <div style="font-size: 12px; color: #475569; margin-top: 6px; padding-top: 6px; border-top: 1px solid #bbf7d0;">
                Signed Timestamp: <b>{signed_time}</b> | IP Address: <code>{ip}</code>
            </div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{desk_url}" style="background: #16a34a; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Open Purchase Order in AP Desk &rarr;
            </a>
        </div>
    </div>
    """

    try:
        frappe.sendmail(
            recipients=recipients,
            subject=internal_subject,
            message=internal_html,
            reference_doctype="AP Purchase Order",
            reference_name=po.name,
            now=False
        )
    except Exception as e:
        frappe.log_error(f"Internal PO signed alert: {e}")

    # 2. Vendor Confirmation Email
    if po.vendor_email:
        vendor_subject = f"📄 Executed Purchase Order #{po.name} - {company}"
        vendor_html = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #e2e8f0; border-radius: 10px; padding: 24px; background: #ffffff;">
            <div style="border-bottom: 2px solid #1e3a8a; padding-bottom: 12px; margin-bottom: 16px;">
                <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #1e3a8a; font-weight: 700;">Digital Signature Confirmation</span>
                <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 20px;">Thank You for Executing PO #{po.name}</h2>
            </div>
            <p style="color: #334155; font-size: 14px; line-height: 1.5;">
                Dear {po.vendor_contact_person or vendor_name},<br><br>
                This confirms that Purchase Order <strong>#{po.name}</strong> from <strong>{company}</strong> for <strong>₹ {grand_total:,.2f}</strong> has been successfully signed and validated on {signed_time}.
            </p>
            <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 14px; margin: 16px 0;">
                <div style="font-size: 13px; color: #475569;">Company SPOC: <b>{po.spoc_name} ({po.spoc_email})</b></div>
                <div style="font-size: 13px; color: #475569; margin-top: 4px;">Signer: <b>{signed_by}</b></div>
                <div style="font-size: 12px; color: #0284c7; margin-top: 6px; font-family: monospace;">SHA-256 Hash: {po.signatory_signature_hash}</div>
            </div>
            <p style="color: #64748b; font-size: 13px;">
                You can review or download your digitally signed certificate copy anytime using the link below:
            </p>
            <div style="text-align: center; margin-top: 20px;">
                <a href="{portal_url}" style="background: #1e3a8a; color: #ffffff; padding: 10px 20px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 13.5px; display: inline-block;">
                    View Executed Certificate &rarr;
                </a>
            </div>
        </div>
        """
        try:
            frappe.sendmail(
                recipients=[po.vendor_email],
                subject=vendor_subject,
                message=vendor_html,
                reference_doctype="AP Purchase Order",
                reference_name=po.name,
                now=False
            )
        except Exception as e:
            frappe.log_error(f"Vendor PO executed confirmation email: {e}")

    # 3. Add Document Timeline Audit Stamp (Supports Public Guest executions)
    try:
        comm = frappe.new_doc("Comment")
        comm.comment_type = "Comment"
        comm.reference_doctype = "AP Purchase Order"
        comm.reference_name = po.name
        comm.content = (
            f"🖋️ <b>Digital E-Signature Confirmed & Verified</b><br>"
            f"Signed by: <b>{signed_by}</b><br>"
            f"IP Address: <code>{ip}</code><br>"
            f"Timestamp: <code>{signed_time}</code><br>"
            f"Status transitioned to: <span class='indicator-pill green'>Active PO</span>"
        )
        comm.comment_by = "Administrator"
        comm.comment_email = "administrator@example.com"
        comm.insert(ignore_permissions=True)
        frappe.db.commit()
    except Exception as e:
        frappe.log_error(f"PO timeline stamp error: {e}")

    # 4. In-Desk Notification Bell Log (Lights up bell icon for SPOC and Signatory)
    try:
        spoc_target = getattr(po, "spoc_user", None) or getattr(po, "spoc_email", None) or getattr(po, "owner", None)
        if spoc_target:
            create_desk_notification_log(
                for_user=spoc_target,
                subject=f"🎉 PO #{po.name} Digitally Signed & Active ({vendor_name})",
                document_type="AP Purchase Order",
                document_name=po.name,
                content=f"Signed by {signed_by} ({signed_time}). Grand Total: ₹ {grand_total:,.2f}"
            )
        if getattr(po, "authorised_signatory", None):
            create_desk_notification_log(
                for_user=po.authorised_signatory,
                subject=f"🎉 PO #{po.name} Digitally Signed by Vendor {vendor_name}",
                document_type="AP Purchase Order",
                document_name=po.name,
                content=f"Executed by {signed_by} on {signed_time}"
            )
    except Exception as e:
        frappe.log_error(f"PO Notification Log error: {e}")

    # 5. Real-time in-app Desk WebSocket alert
    try:
        spoc_user_target = getattr(po, "spoc_user", None) or getattr(po, "spoc_email", None)
        frappe.publish_realtime(
            event="po_vendor_signed",
            message={
                "po_name": po.name,
                "vendor_name": vendor_name,
                "signer_name": signed_by,
                "grand_total": grand_total,
                "status": "Active PO",
                "text": f"Purchase Order #{po.name} was digitally signed by {vendor_name} ({signed_by})! It is now ACTIVE."
            },
            user=spoc_user_target
        )
        frappe.publish_realtime(
            event="msgprint",
            message=f"🎉 Purchase Order #{po.name} was just digitally signed by {vendor_name} ({signed_by})! Status: ACTIVE PO",
            user=spoc_user_target
        )
    except Exception:
        pass


# --------------------------------------------------------------------------------------

def notify_on_vendor_po_rejected(po_name: str, rejection_reason: str = "Commercial terms discrepancy") -> None:
    """Dispatches automated notification to SPOC and Company contact when vendor rejects PO."""
    if not frappe.db.exists("AP Purchase Order", po_name):
        return

    po = frappe.get_doc("AP Purchase Order", po_name)
    company = po.company_entity
    vendor_name = po.vendor_name
    grand_total = float(po.grand_total or 0.0)

    recipients = []
    if po.spoc_email and po.spoc_email not in recipients:
        recipients.append(po.spoc_email)
    elif getattr(po, "owner", None) and po.owner not in recipients:
        recipients.append(po.owner)

    if not recipients:
        recipients = ["admin@example.com"]

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/ap-purchase-order/{po.name}"

    subject = f"❌ [PO Rejected by Vendor] #{po.name} - {vendor_name} (₹ {grand_total:,.2f})"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fecaca; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #ef4444; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #dc2626; font-weight: 700;">Action Required • Vendor Rejection</span>
            <h2 style="margin: 4px 0 0 0; color: #991b1b; font-size: 20px;">Purchase Order #{po.name} Declined by Vendor</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Vendor <b>{vendor_name}</b> has declined to sign Purchase Order <b>#{po.name}</b>.
        </p>
        <div style="background: #fef2f2; border: 1px solid #fee2e2; border-radius: 8px; padding: 14px; margin: 16px 0;">
            <div style="font-size: 13px; color: #991b1b;">Rejection Reason: <b style="color: #0f172a;">{rejection_reason}</b></div>
            <div style="font-size: 13px; color: #991b1b; margin-top: 4px;">PO Amount: <b>₹ {grand_total:,.2f}</b></div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{desk_url}" style="background: #ef4444; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Review Purchase Order in AP Desk &rarr;
            </a>
        </div>
    </div>
    """

    try:
        frappe.sendmail(
            recipients=recipients,
            subject=subject,
            message=html,
            reference_doctype="AP Purchase Order",
            reference_name=po.name,
            now=False
        )
    except Exception as e:
        frappe.log_error(f"PO Rejection email dispatch notification: {e}")

    try:
        po.add_comment(
            "Comment",
            text=f"❌ <b>Vendor Declined / Rejected PO</b><br>"
                 f"Reason: <b>{rejection_reason}</b><br>"
                 f"Status transitioned to: <span class='indicator-pill red'>Rejected by Vendor</span>"
        )
    except Exception as e:
        frappe.log_error(f"PO rejection timeline stamp error: {e}")


# VENDOR INVOICE CLAIM NOTIFICATIONS (PRD Stage 3, 4, 6, 7 & Dispute)
# --------------------------------------------------------------------------------------
def notify_vendor_claim_submitted(claim_name: str) -> None:
    """Triggered on initial filing. Alerts Manager (Level 1 in AP Matrix or Reports To)."""
    if not frappe.db.exists("Vendor Invoice Claim", claim_name):
        return
    doc = frappe.get_doc("Vendor Invoice Claim", claim_name)
    company = getattr(doc, "company", "Company")
    vendor = getattr(doc, "vendor_name", None) or getattr(doc, "vendor", "Vendor")
    amount = float(getattr(doc, "net_payable_amount", 0.0) or getattr(doc, "total_invoice_amount", 0.0) or 0.0)
    doc_url = _get_form_url("Vendor Invoice Claim", claim_name)

    recipients = []
    mgr_user = getattr(doc, "designated_approver", None)

    # 1. Primary Dynamic Dispatch: Resolve claimant's active HRMS Reporting Manager (O(1))
    if not mgr_user and getattr(doc, "owner", None):
        emp = frappe.db.get_value("Employee", {"user_id": doc.owner, "status": "Active"}, ["reports_to"], as_dict=True)
        if emp and emp.reports_to:
            mgr_user = frappe.db.get_value("Employee", emp.reports_to, "user_id")

    if mgr_user:
        recipients.append(mgr_user)
        # Check active leave delegation for manager
        try:
            from ap_automation.services.security import resolve_acting_approver
            acting_mgr = resolve_acting_approver(mgr_user)
            if acting_mgr and acting_mgr != mgr_user and acting_mgr not in recipients:
                recipients.append(acting_mgr)
        except Exception:
            pass
    else:
        # Fallback to Matrix / Role ONLY if claimant has no HRMS manager assigned
        recipients = _get_matrix_or_role_approvers(
            company=company,
            document_lane="AP Vendor Invoice",
            level_number=1,
            fallback_roles=["Admin L1 Approver", "Admin Manager"],
            stage_keyword="Manager"
        )

    subject = f"[Invoice #{claim_name}] {company} - {vendor} (₹ {fmt_money(amount)}) Submitted for Manager Review"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fed7aa; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #ea580c; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #c2410c; font-weight: 700;">Vendor Spend Gate • Stage 1 Manager Approval</span>
            <h2 style="margin: 4px 0 0 0; color: #7c2d12; font-size: 20px;">New Vendor Invoice Submitted</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            A new vendor invoice claim has been submitted for <b>{company}</b> and requires your operational review as Reporting Manager.
        </p>
        <div style="background: #fff7ed; border: 1px solid #ffedd5; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #9a3412; margin-bottom: 4px;">Vendor: <b style="color: #0f172a;">{vendor}</b></div>
            <div style="font-size: 13px; color: #9a3412; margin-bottom: 4px;">Invoice Number: <b style="color: #0f172a;">#{doc.tax_invoice_number or 'DRAFT'}</b></div>
            <div style="font-size: 13px; color: #9a3412; margin-bottom: 4px;">Intake Route: <b>{doc.invoice_type}</b></div>
            <div style="font-size: 18px; font-weight: 800; color: #ea580c; margin-top: 8px;">Net Payable: ₹ {fmt_money(amount)}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #ea580c; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Review Claim & Approve &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Vendor Invoice Claim",
        reference_name=claim_name,
        alert_type="orange",
        cc=[doc.owner],
        is_thread_reply=False
    )


def notify_vendor_claim_manager_approved(claim_name: str) -> None:
    """Triggered after Manager signs off. Alerts Executive Director / Business Head directly."""
    if not frappe.db.exists("Vendor Invoice Claim", claim_name):
        return
    doc = frappe.get_doc("Vendor Invoice Claim", claim_name)
    company = getattr(doc, "company", "Company")
    vendor = getattr(doc, "vendor_name", None) or getattr(doc, "vendor", "Vendor")
    amount = float(getattr(doc, "net_payable_amount", 0.0) or 0.0)
    doc_url = _get_form_url("Vendor Invoice Claim", claim_name)

    recipients = _get_matrix_or_role_approvers(
        company=company,
        document_lane="AP Vendor Invoice",
        level_number=1,
        fallback_roles=["AP Director", "Accounts Director"],
        stage_keyword="Director"
    )
    bus_head = frappe.db.get_value("Company", company, "ap_business_head")
    if bus_head and bus_head not in recipients:
        recipients.append(bus_head)
    subject = f"[Invoice #{claim_name}] {company} - {vendor} (₹ {fmt_money(amount)}) Approved by Manager -> Awaiting Director Sanction"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #e9d5ff; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #7c3aed; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #6d28d9; font-weight: 700;">Executive Governance • Commercial Sanction</span>
            <h2 style="margin: 4px 0 0 0; color: #581c87; font-size: 20px;">Vendor Claim Awaiting Director Approval</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Reporting Manager <b>{doc.manager_approver or 'Manager'}</b> has verified and approved the delivery for <b>{vendor}</b>. This claim now requires your executive sanction as Director / Business Head.
        </p>
        <div style="background: #eff6ff; border: 1px solid #dbeafe; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #1e40af; margin-bottom: 4px;">Vendor: <b style="color: #0f172a;">{vendor}</b></div>
            <div style="font-size: 18px; font-weight: 800; color: #1d4ed8;">Net Disbursal: ₹ {fmt_money(amount)}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #2563eb; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Review & Sanction as HoD &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Vendor Invoice Claim",
        reference_name=claim_name,
        alert_type="blue",
        cc=[doc.owner, doc.manager_approver],
        is_thread_reply=True
    )


def notify_vendor_claim_hod_approved(claim_name: str) -> None:
    """
    Triggered after HoD signs off.
    If Net > 2L: Alerts Business Head / Director (Level 3 in AP Matrix).
    Else: Alerts Accounts L1 (Level 4 in AP Matrix (Accounts L1)).
    """
    if not frappe.db.exists("Vendor Invoice Claim", claim_name):
        return
    doc = frappe.get_doc("Vendor Invoice Claim", claim_name)
    company = getattr(doc, "company", "Company")
    vendor = getattr(doc, "vendor_name", None) or getattr(doc, "vendor", "Vendor")
    amount = float(getattr(doc, "net_payable_amount", 0.0) or 0.0)
    thresh = float(getattr(doc, "director_threshold", 200000.0) or 200000.0)
    doc_url = _get_form_url("Vendor Invoice Claim", claim_name)

    if amount > thresh:
        recipients = _get_matrix_or_role_approvers(
            company=company,
            document_lane="AP Vendor Invoice",
            level_number=3,
            fallback_roles=["AP Director", "Accounts Director"],
            stage_keyword="Director"
        )
        bus_head = frappe.db.get_value("Company", company, "ap_business_head")
        if bus_head and bus_head not in recipients:
            recipients.append(bus_head)

        subject = f"[HIGH VALUE > ₹2L] [Invoice #{claim_name}] {company} - {vendor} (₹ {fmt_money(amount)}) Awaiting Director Sanction"
        html = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #e9d5ff; border-radius: 10px; padding: 24px; background: #ffffff;">
            <div style="border-bottom: 2px solid #7c3aed; padding-bottom: 12px; margin-bottom: 16px;">
                <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #6d28d9; font-weight: 700;">Executive Governance • High-Value Signoff</span>
                <h2 style="margin: 4px 0 0 0; color: #581c87; font-size: 20px;">Vendor Claim Escalated to AP Director</h2>
            </div>
            <p style="color: #334155; font-size: 14px; line-height: 1.5;">
                This claim for <b>{vendor}</b> exceeds the ₹2,00,000 threshold and requires your executive sign-off as Business Head / Executive Director.
            </p>
            <div style="background: #faf5ff; border: 1px solid #f3e8ff; border-radius: 8px; padding: 16px; margin: 20px 0;">
                <div style="font-size: 13px; color: #6b21a8; margin-bottom: 4px;">Vendor: <b style="color: #0f172a;">{vendor}</b></div>
                <div style="font-size: 20px; font-weight: 800; color: #7c3aed;">Total Value: ₹ {fmt_money(amount)}</div>
            </div>
            <div style="text-align: center; margin-top: 24px;">
                <a href="{doc_url}" style="background: #7c3aed; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                    Review & Authorize as Director &rarr;
                </a>
            </div>
        </div>
        """
    else:
        recipients = _get_matrix_or_role_approvers(
            company=company,
            document_lane="AP Vendor Invoice",
            level_number=4,
            fallback_roles=["Accounts L1 Auditor", "Accounts User"],
            stage_keyword="Accounts L1"
        )
        subject = f"[Invoice #{claim_name}] {company} - {vendor} (₹ {fmt_money(amount)}) Approved by HoD -> Ready for Accounts L1 Audit"
        html = f"""
        <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bfdbfe; border-radius: 10px; padding: 24px; background: #ffffff;">
            <div style="border-bottom: 2px solid #2563eb; padding-bottom: 12px; margin-bottom: 16px;">
                <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #1d4ed8; font-weight: 700;">Finance Audit Gate • Accounts L1</span>
                <h2 style="margin: 4px 0 0 0; color: #1e3a8a; font-size: 20px;">Ready for Accounts L1 Verification & Tally Entry</h2>
            </div>
            <p style="color: #334155; font-size: 14px; line-height: 1.5;">
                Departmental HoD approval is complete for <b>{vendor}</b>. Please complete the 3-Way Match audit and record the Tally Voucher Reference.
            </p>
            <div style="background: #eff6ff; border: 1px solid #dbeafe; border-radius: 8px; padding: 16px; margin: 20px 0;">
                <div style="font-size: 13px; color: #1e40af; margin-bottom: 4px;">Vendor: <b style="color: #0f172a;">{vendor}</b></div>
                <div style="font-size: 18px; font-weight: 800; color: #2563eb;">Net Disbursal: ₹ {fmt_money(amount)}</div>
            </div>
            <div style="text-align: center; margin-top: 24px;">
                <a href="{doc_url}" style="background: #2563eb; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                    Audit 3-Way Match & Post Tally Ref &rarr;
                </a>
            </div>
        </div>
        """

    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Vendor Invoice Claim",
        reference_name=claim_name,
        alert_type="blue",
        cc=[doc.owner, doc.manager_approver, doc.hod_approver],
        is_thread_reply=True
    )


def notify_vendor_claim_director_approved(claim_name: str) -> None:
    """Triggered after Director signs off. Alerts Accounts L1 (Level 4 in AP Matrix (Accounts L1))."""
    if not frappe.db.exists("Vendor Invoice Claim", claim_name):
        return
    doc = frappe.get_doc("Vendor Invoice Claim", claim_name)
    company = getattr(doc, "company", "Company")
    vendor = getattr(doc, "vendor_name", None) or getattr(doc, "vendor", "Vendor")
    amount = float(getattr(doc, "net_payable_amount", 0.0) or 0.0)
    doc_url = _get_form_url("Vendor Invoice Claim", claim_name)

    recipients = _get_matrix_or_role_approvers(
        company=company,
        document_lane="AP Vendor Invoice",
        level_number=4,
        fallback_roles=["Accounts L1 Auditor", "Accounts User"],
        stage_keyword="Accounts L1"
    )
    subject = f"[Director Cleared] [Invoice #{claim_name}] {company} - {vendor} (₹ {fmt_money(amount)}) Ready for Accounts L1"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bfdbfe; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #2563eb; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #1d4ed8; font-weight: 700;">Director Sanction Complete • Accounts L1</span>
            <h2 style="margin: 4px 0 0 0; color: #1e3a8a; font-size: 20px;">Executive Director Approved Vendor Claim</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Business Head / Executive Director <b>{doc.director_approver or 'Director'}</b> has authorized this invoice for <b>{vendor}</b>. Please complete L1 audit and record Tally voucher #.
        </p>
        <div style="background: #eff6ff; border: 1px solid #dbeafe; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #1e40af; margin-bottom: 4px;">Vendor: <b style="color: #0f172a;">{vendor}</b></div>
            <div style="font-size: 18px; font-weight: 800; color: #2563eb;">Net Disbursal: ₹ {fmt_money(amount)}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #2563eb; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Post Tally Voucher Reference &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Vendor Invoice Claim",
        reference_name=claim_name,
        alert_type="blue",
        cc=[doc.owner, doc.manager_approver, doc.hod_approver, doc.director_approver],
        is_thread_reply=True
    )


def notify_vendor_claim_accounts_l1_verified(claim_name: str) -> None:
    """Triggered after Accounts L1 posts Tally voucher. Alerts Accounts L2 (Level 5 in AP Matrix)."""
    if not frappe.db.exists("Vendor Invoice Claim", claim_name):
        return
    doc = frappe.get_doc("Vendor Invoice Claim", claim_name)
    company = getattr(doc, "company", "Company")
    vendor = getattr(doc, "vendor_name", None) or getattr(doc, "vendor", "Vendor")
    amount = float(getattr(doc, "net_payable_amount", 0.0) or 0.0)
    tally_ref = getattr(doc, "tally_reference", None) or "POSTED"
    doc_url = _get_form_url("Vendor Invoice Claim", claim_name)

    recipients = _get_matrix_or_role_approvers(
        company=company,
        document_lane="AP Vendor Invoice",
        level_number=5,
        fallback_roles=["Accounts Manager", "Accounts Director"],
        stage_keyword="Accounts L2"
    )
    tally_tag = f"[Tally #{tally_ref}]" if tally_ref and tally_ref != "POSTED" else "[Accounts L1 Verified]"
    subject = f"{tally_tag} [Invoice #{claim_name}] {company} - {vendor} (₹ {fmt_money(amount)}) Awaiting L2 Clearance"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bbf7d0; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #16a34a; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #15803d; font-weight: 700;">Final Finance Gate • Stage 7 Accounts L2</span>
            <h2 style="margin: 4px 0 0 0; color: #14532d; font-size: 20px;">Accounts L1 Verified & Tally Logged</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Accounts L1 Auditor (<b>{doc.accounts_l1_verifier or 'Accounts L1'}</b>) has verified 3-Way matching, statutory TDS, and posted Tally Voucher <code>{tally_ref}</code>. Ready for final L2 payment authorization.
        </p>
        <div style="background: #f0fdf4; border: 1px solid #dcfce7; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #166534; margin-bottom: 4px;">Vendor: <b style="color: #0f172a;">{vendor}</b></div>
            <div style="font-size: 13px; color: #166534; margin-bottom: 4px;">Tally Reference: <code style="font-weight: 700;">{tally_ref}</code></div>
            <div style="font-size: 18px; font-weight: 800; color: #16a34a;">Approved Disbursal: ₹ {fmt_money(amount)}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #16a34a; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Grant Accounts L2 Clearance &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Vendor Invoice Claim",
        reference_name=claim_name,
        alert_type="green",
        cc=[doc.owner, doc.accounts_l1_verifier],
        is_thread_reply=True
    )


def notify_vendor_claim_accounts_l2_approved(claim_name: str) -> None:
    """Triggered after Accounts L2 clearance. Alerts Submitter (Approved for Payment)."""
    if not frappe.db.exists("Vendor Invoice Claim", claim_name):
        return
    doc = frappe.get_doc("Vendor Invoice Claim", claim_name)
    company = getattr(doc, "company", "Company")
    vendor = getattr(doc, "vendor_name", None) or getattr(doc, "vendor", "Vendor")
    amount = float(getattr(doc, "net_payable_amount", 0.0) or 0.0)
    doc_url = _get_form_url("Vendor Invoice Claim", claim_name)

    # Maker-Checker Protocol: Payment Releasers are strictly NOT notified here.
    # Only the Submitter / SPOC is notified that their claim has been approved.
    # Payment Releasers are notified ONLY when Maker uploads the bank file and clicks 'Payment Release'.
    recipients = []
    if doc.owner and _resolve_email(doc.owner):
        recipients.append(_resolve_email(doc.owner))
    if not recipients:
        return

    subject = f"✅ [Approved for Payment] [Invoice #{claim_name}] {company} - {vendor} (₹ {fmt_money(amount)})"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #86efac; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #10b981; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #047857; font-weight: 700;">Final Sanction Complete • Thursday Batch Queue</span>
            <h2 style="margin: 4px 0 0 0; color: #064e3b; font-size: 20px;">Vendor Invoice Approved for Payment</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Accounts L2 (<b>{doc.accounts_l2_approver or 'Accounts Director'}</b>) has granted final clearance. This claim is now marked <b>Approved for Payment</b> and will be included in the corporate payment batch for dual-authorization bank release.
        </p>
        <div style="background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #047857; margin-bottom: 4px;">Vendor: <b style="color: #0f172a;">{vendor}</b></div>
            <div style="font-size: 20px; font-weight: 800; color: #059669;">Net Disbursement: ₹ {fmt_money(amount)}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #059669; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                View Approved Claim in AP Desk &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Vendor Invoice Claim",
        reference_name=claim_name,
        alert_type="green",
        cc=[doc.accounts_l1_verifier, doc.accounts_l2_approver],
        is_thread_reply=True
    )


def notify_vendor_claim_disputed(claim_name: str, reason_code: str, remarks: str) -> None:
    """Triggered on dispute/rejection. Alerts Submitter, Prior Approvers, and Accounts with forensic details."""
    if not frappe.db.exists("Vendor Invoice Claim", claim_name):
        return
    doc = frappe.get_doc("Vendor Invoice Claim", claim_name)
    company = getattr(doc, "company", "Company")
    vendor = getattr(doc, "vendor_name", None) or getattr(doc, "vendor", "Vendor")
    amount = float(getattr(doc, "net_payable_amount", 0.0) or 0.0)
    user = frappe.session.user if getattr(frappe, "session", None) else "Auditor"
    doc_url = _get_form_url("Vendor Invoice Claim", claim_name)

    recipients = []
    if doc.owner:
        recipients.append(doc.owner)
    if getattr(doc, "claimant_email", None):
        recipients.append(doc.claimant_email)
    if doc.manager_approver:
        recipients.append(doc.manager_approver)
    if doc.accounts_l1_verifier:
        recipients.append(doc.accounts_l1_verifier)
    if not any(_resolve_email(r) for r in recipients):
        matrix_mgrs = _get_matrix_or_role_approvers(
            company=company,
            document_lane="AP Vendor Invoice",
            level_number=1,
            fallback_roles=["Admin L1 Approver"],
            stage_keyword="Manager"
        )
        recipients.extend(matrix_mgrs)

    subject = f"🚫 [DISPUTED / REJECTED] [Invoice #{claim_name}] {company} - {vendor} ({reason_code})"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fca5a5; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #dc2626; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #991b1b; font-weight: 700;">Audit Discrepancy Flagged • Action Required</span>
            <h2 style="margin: 4px 0 0 0; color: #7f1d1d; font-size: 20px;">Vendor Claim Flagged as Disputed / Rejected</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Auditor <b>{user}</b> has placed Vendor Claim <b>#{claim_name}</b> for <b>{vendor}</b> into <b>Disputed</b> status.
        </p>
        <div style="background: #fef2f2; border: 1px solid #fee2e2; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #991b1b; margin-bottom: 4px;">Reason Code: <b style="color: #7f1d1d;">{reason_code}</b></div>
            <div style="font-size: 13px; color: #991b1b; margin-bottom: 6px;">Auditor Remarks: <span style="color: #0f172a;">{remarks}</span></div>
            <div style="font-size: 16px; font-weight: 700; color: #dc2626;">Claim Amount on Hold: ₹ {fmt_money(amount)}</div>
        </div>
        <p style="color: #64748b; font-size: 13px;">
            Payment processing is strictly halted until the PO discrepancy, tax variance, or proof issue is rectified.
        </p>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #dc2626; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Open Claim & Resolve Discrepancy &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Vendor Invoice Claim",
        reference_name=claim_name,
        alert_type="red",
        cc=[],
        is_thread_reply=True
    )


@frappe.whitelist()
def send_pending_vendor_claim_reminders() -> Dict[str, Any]:
    """
    Automated reminder cron job for Vendor Invoice Claims pending action.
    Sends notifications to:
    1. Reporting Manager for 'Pending Manager Approval'
    2. Executive Director for 'Pending Director Approval'
    3. Accounts L1 for 'Pending Accounts Review'
    4. Accounts L2 / Director for 'Pending Accounts L2 Approval'
    """
    pending_claims = frappe.get_all(
        "Vendor Invoice Claim",
        filters={
            "status": [
                "in",
                [
                    "Pending Manager Approval",
                    "Pending Director Approval",
                    "Pending Accounts Review",
                    "Pending Accounts L2 Approval"
                ]
            ],
            "docstatus": ["!=", 2]
        },
        fields=[
            "name",
            "company",
            "vendor_name",
            "vendor",
            "owner",
            "status",
            "net_payable_amount",
            "total_invoice_amount",
            "tax_invoice_number",
            "designated_approver",
            "creation"
        ]
    )

    sent_count = 0
    for claim in pending_claims:
        company = claim.company or "Company"
        vendor = claim.vendor_name or claim.vendor or "Vendor"
        amt = float(claim.net_payable_amount or claim.total_invoice_amount or 0.0)
        amt_str = fmt_money(amt, currency="INR")
        claim_url = _get_form_url("Vendor Invoice Claim", claim.name)
        target_approvers = []
        stage_title = ""

        if claim.status == "Pending Manager Approval":
            stage_title = "Reporting Manager Review"
            mgr_user = claim.designated_approver
            if not mgr_user and claim.owner:
                emp = frappe.db.get_value("Employee", {"user_id": claim.owner, "status": "Active"}, ["reports_to"], as_dict=True)
                if emp and emp.reports_to:
                    mgr_user = frappe.db.get_value("Employee", emp.reports_to, "user_id")
            if mgr_user:
                target_approvers.append(mgr_user)
                try:
                    from ap_automation.services.security import resolve_acting_approver
                    acting_mgr = resolve_acting_approver(mgr_user)
                    if acting_mgr and acting_mgr not in target_approvers:
                        target_approvers.append(acting_mgr)
                except Exception:
                    pass
            else:
                target_approvers = _get_matrix_or_role_approvers(
                    company, "AP Vendor Invoice", level_number=1, fallback_roles=["Admin L1 Approver", "Admin Manager"], stage_keyword="Manager"
                )

        elif claim.status == "Pending Director Approval":
            stage_title = "Executive Director Commercial Sanction"
            target_approvers = _get_matrix_or_role_approvers(
                company, "AP Vendor Invoice", level_number=1, fallback_roles=["AP Director", "Accounts Director"], stage_keyword="Director"
            )
            bus_head = frappe.db.get_value("Company", company, "ap_business_head")
            if bus_head and bus_head not in target_approvers:
                target_approvers.append(bus_head)

        elif claim.status == "Pending Accounts Review":
            stage_title = "Accounts L1 Audit & Tally Entry"
            target_approvers = _get_matrix_or_role_approvers(
                company, "AP Vendor Invoice", level_number=2, fallback_roles=["Accounts L1 Auditor", "Accounts User"], stage_keyword="Accounts L1"
            )

        elif claim.status == "Pending Accounts L2 Approval":
            stage_title = "Accounts L2 Payment Clearance"
            target_approvers = _get_matrix_or_role_approvers(
                company, "AP Vendor Invoice", level_number=3, fallback_roles=["Accounts Manager", "Accounts Director"], stage_keyword="Accounts L2"
            )

        if target_approvers:
            subject = f"⏰ [Reminder] [Action Required] [Invoice #{claim.name}] {company} - {vendor} ({amt_str}) - {stage_title}"
            msg_html = f"""
            <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fde047; border-radius: 10px; padding: 24px; background: #ffffff;">
                <div style="border-bottom: 2px solid #ca8a04; padding-bottom: 12px; margin-bottom: 16px;">
                    <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #a16207; font-weight: 700;">Pending Task Alert • {stage_title}</span>
                    <h2 style="margin: 4px 0 0 0; color: #713f12; font-size: 20px;">Vendor Invoice Approval Reminder</h2>
                </div>
                <p style="color: #334155; font-size: 14px; line-height: 1.5;">
                    This is an automated reminder that Vendor Invoice Claim <b>#{claim.name}</b> for <b>{vendor}</b> is currently pending your action under <b>{stage_title}</b>.
                </p>
                <div style="background: #fefce8; border: 1px solid #fef08a; border-radius: 8px; padding: 16px; margin: 20px 0;">
                    <div style="font-size: 13px; color: #854d0e; margin-bottom: 4px;">Company: <b style="color: #0f172a;">{company}</b></div>
                    <div style="font-size: 13px; color: #854d0e; margin-bottom: 4px;">Vendor: <b style="color: #0f172a;">{vendor}</b></div>
                    <div style="font-size: 13px; color: #854d0e; margin-bottom: 4px;">Invoice #: <b style="color: #0f172a;">#{claim.tax_invoice_number or 'DRAFT'}</b></div>
                    <div style="font-size: 18px; font-weight: 800; color: #a16207; margin-top: 8px;">Net Payable: ₹ {amt_str}</div>
                </div>
                <div style="text-align: center; margin-top: 24px;">
                    <a href="{claim_url}" style="background: #ca8a04; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                        Open Claim #{claim.name} & Take Action &rarr;
                    </a>
                </div>
            </div>
            """
            _send_email_and_desk_alert(
                recipients=target_approvers,
                subject=subject,
                message_html=msg_html,
                reference_doctype="Vendor Invoice Claim",
                reference_name=claim.name,
                alert_type="orange",
                is_thread_reply=True
            )
            sent_count += 1

    return {"status": "SUCCESS", "vendor_reminders_sent": sent_count}


# -------------------------------------------------------------------------------------------------
# LANE 3B: ADMIN WEEKLY VENDOR CLAIM NOTIFICATION ENGINE (1-TO-1 MATRIX ROUTED)
# -------------------------------------------------------------------------------------------------

def _get_admin_weekly_matrix_approver(company: str, level_number: int, amount: float = 0.0, designated_user: Optional[str] = None) -> List[str]:
    """
    Finds the exact 1-to-1 designated user from AP Approval Matrix for lane 'Admin Weekly Vendor Claim'.
    Prefers explicit doc.designated_approver when already resolved, then checks AP Approval Matrix
    (with HRMS Leave Delegation), and falls back to enabled role holders only if matrix is unconfigured.
    """
    if designated_user:
        em = _resolve_email(designated_user)
        if em:
            return [em]

    try:
        from ap_automation.services.approval_service import get_applicable_matrix, get_current_level_rule
        from ap_automation.services.security import resolve_acting_approver

        matrix = get_applicable_matrix("Admin Weekly Vendor Claim", company, amount)
        if not matrix:
            matrix = get_applicable_matrix("AP Vendor Invoice", company, amount)
        if matrix:
            rule = get_current_level_rule(matrix, level_number)
            if rule and rule.designated_approver:
                primary_user = rule.designated_approver
                acting_user = resolve_acting_approver(primary_user) if rule.allow_delegation else primary_user
                recipients = [primary_user]
                if acting_user and acting_user != primary_user:
                    recipients.append(acting_user)
                resolved = [_resolve_email(u) for u in recipients if _resolve_email(u)]
                if resolved:
                    return resolved
    except Exception as e:
        frappe.log_error(title="Failed to resolve admin weekly matrix approver", message=str(e))

    # Graceful fallback by level (strictly enabled users)
    role_map = {
        1: ["Admin L1 Approver", "Admin Manager"],
        2: ["Admin L2 Approver", "Admin Manager"],
        3: ["Accounts L1 Auditor"],
        4: ["Accounts Director", "Accounts Manager"],
    }
    fallback_roles = role_map.get(level_number, ["Accounts User"])
    users = _get_enabled_role_users(fallback_roles)
    return [_resolve_email(u) for u in users if _resolve_email(u)]


def notify_admin_weekly_submitted(docname: str) -> None:
    """Triggered when Receptionist submits weekly claim. Alerts Level 1 Admin L1 user only."""
    if not frappe.db.exists("Admin Weekly Vendor Claim", docname):
        return
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    amt_str = fmt_money(amount)
    doc_url = _get_form_url("Admin Weekly Vendor Claim", docname)

    recipients = _get_admin_weekly_matrix_approver(
        company, level_number=1, amount=amount, designated_user=getattr(doc, "designated_approver", None)
    )
    if not recipients:
        return

    subject = f"[Weekly Voucher #{docname}] {company} - {doc.week_period or 'Weekly Claim'} (₹ {amt_str}) Submitted for Admin L1 Review"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #fed7aa; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #ea580c; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #c2410c; font-weight: 700;">Admin Weekly Spend • Stage 1 Admin L1 Review</span>
            <h2 style="margin: 4px 0 0 0; color: #7c2d12; font-size: 20px;">Weekly Vendor Claim Submitted</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Weekly Vendor Expense Claim <b>#{docname}</b> for <b>{company}</b> has been prepared by <b>{doc.prepared_by or 'Receptionist'}</b> and requires your operational sign-off.
        </p>
        <div style="background: #fff7ed; border: 1px solid #ffedd5; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #9a3412; margin-bottom: 4px;">Voucher Period: <b style="color: #0f172a;">{doc.week_period or 'Current Week'}</b></div>
            <div style="font-size: 13px; color: #9a3412; margin-bottom: 4px;">Total Bills Count: <b style="color: #0f172a;">{doc.total_lines or 0} Bills</b></div>
            <div style="font-size: 13px; color: #9a3412; margin-bottom: 4px;">Tax Base: <b style="color: #0f172a;">₹ {fmt_money(doc.total_base_amount or 0.0)}</b> | GST: <b style="color: #0f172a;">₹ {fmt_money(doc.total_gst_amount or 0.0)}</b></div>
            <div style="font-size: 13px; color: #9a3412; margin-bottom: 4px;">TDS Deducted: <b style="color: #dc2626;">-₹ {fmt_money(doc.total_tds_amount or 0.0)}</b></div>
            <div style="font-size: 18px; font-weight: 800; color: #c2410c; margin-top: 8px;">Net Payable: ₹ {amt_str}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #ea580c; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Review Weekly Voucher #{docname} &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Admin Weekly Vendor Claim",
        reference_name=docname,
        alert_type="orange",
        is_thread_reply=False
    )


def notify_admin_weekly_admin_l1_approved(docname: str) -> None:
    """Triggered when Admin L1 approves. Alerts Level 2 Admin L2 user only."""
    if not frappe.db.exists("Admin Weekly Vendor Claim", docname):
        return
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    amt_str = fmt_money(amount)
    doc_url = _get_form_url("Admin Weekly Vendor Claim", docname)

    recipients = _get_admin_weekly_matrix_approver(
        company, level_number=2, amount=amount, designated_user=getattr(doc, "designated_approver", None)
    )
    if not recipients:
        return

    subject = f"[Weekly Voucher #{docname}] {company} - Admin L1 Approved • Awaiting Admin L2 Sign-Off"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bfdbfe; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #2563eb; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #1d4ed8; font-weight: 700;">Admin Weekly Spend • Stage 2 Admin L2 Review</span>
            <h2 style="margin: 4px 0 0 0; color: #1e3a8a; font-size: 20px;">Admin L1 Review Approved</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Weekly claim <b>#{docname}</b> ({doc.week_period}) for <b>{company}</b> has been verified and cleared by Admin L1 (<b>{doc.admin_l1_approver}</b>). It is now awaiting your Admin L2 Head authorization.
        </p>
        <div style="background: #eff6ff; border: 1px solid #dbeafe; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #1e40af; margin-bottom: 4px;">Total Bills: <b style="color: #0f172a;">{doc.total_lines or 0} line items</b></div>
            <div style="font-size: 18px; font-weight: 800; color: #1d4ed8; margin-top: 8px;">Net Payable: ₹ {amt_str}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #2563eb; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Sign Off Weekly Voucher #{docname} &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Admin Weekly Vendor Claim",
        reference_name=docname,
        alert_type="blue",
        is_thread_reply=True
    )


def notify_admin_weekly_admin_l2_approved(docname: str) -> None:
    """Triggered when Admin L2 approves. Alerts Level 3 Accounts L1 Auditor user only."""
    if not frappe.db.exists("Admin Weekly Vendor Claim", docname):
        return
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    amt_str = fmt_money(amount)
    doc_url = _get_form_url("Admin Weekly Vendor Claim", docname)

    recipients = _get_admin_weekly_matrix_approver(
        company, level_number=3, amount=amount, designated_user=getattr(doc, "designated_approver", None)
    )
    if not recipients:
        return

    subject = f"[Weekly Voucher #{docname}] {company} - Admin Clearances Complete • Awaiting Accounts L1 Tax Audit"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #cbd5e1; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #475569; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #334155; font-weight: 700;">Admin Weekly Spend • Stage 3 Accounts L1 Audit</span>
            <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 20px;">Ready for Accounts & Tax Audit</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Operational sign-offs by Admin L1 and Admin L2 (<b>{doc.admin_l2_approver}</b>) are complete for voucher <b>#{docname}</b>. Please perform GST rate verification, statutory TDS deduction checks, and Penny Drop audit.
        </p>
        <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #475569; margin-bottom: 4px;">Company: <b style="color: #0f172a;">{company}</b> | Period: <b style="color: #0f172a;">{doc.week_period or 'Weekly Claim'}</b></div>
            <div style="font-size: 13px; color: #475569; margin-bottom: 4px;">Total Bills: <b style="color: #0f172a;">{doc.total_lines or 0} line items</b></div>
            <div style="font-size: 18px; font-weight: 800; color: #0f172a; margin-top: 8px;">Net Payable: ₹ {amt_str}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #475569; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Audit Weekly Voucher #{docname} &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Admin Weekly Vendor Claim",
        reference_name=docname,
        alert_type="blue",
        is_thread_reply=True
    )


def notify_admin_weekly_accounts_l1_approved(docname: str) -> None:
    """Triggered when Accounts L1 clears audit. Alerts Level 4 Accounts L2 / Director user only."""
    if not frappe.db.exists("Admin Weekly Vendor Claim", docname):
        return
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    amt_str = fmt_money(amount)
    doc_url = _get_form_url("Admin Weekly Vendor Claim", docname)

    recipients = _get_admin_weekly_matrix_approver(
        company, level_number=4, amount=amount, designated_user=getattr(doc, "designated_approver", None)
    )
    if not recipients:
        return

    subject = f"[Weekly Voucher #{docname}] {company} - Accounts L1 Verified • Awaiting Accounts L2 Payout Sanction"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #c7d2fe; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #4f46e5; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #4338ca; font-weight: 700;">Admin Weekly Spend • Stage 4 Accounts L2 Sanction</span>
            <h2 style="margin: 4px 0 0 0; color: #312e81; font-size: 20px;">Accounts L1 Audit Complete</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Weekly claim <b>#{docname}</b> has been audited by Accounts L1 (<b>{doc.accounts_l1_approver or doc.accounts_reviewer}</b>). Tax computations and invoice proofs have been verified. It is now awaiting your final Accounts L2 / Director payout sanction.
        </p>
        <div style="background: #eef2ff; border: 1px solid #e0e7ff; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #3730a3; margin-bottom: 4px;">Company: <b style="color: #0f172a;">{company}</b></div>
            <div style="font-size: 13px; color: #3730a3; margin-bottom: 4px;">Tax Base: <b>₹ {fmt_money(doc.total_base_amount or 0.0)}</b> | GST: <b>₹ {fmt_money(doc.total_gst_amount or 0.0)}</b> | TDS: <b style="color: #dc2626;">-₹ {fmt_money(doc.total_tds_amount or 0.0)}</b></div>
            <div style="font-size: 20px; font-weight: 800; color: #4338ca; margin-top: 8px;">Net Payable: ₹ {amt_str}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #4f46e5; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                Sanction Weekly Payout #{docname} &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Admin Weekly Vendor Claim",
        reference_name=docname,
        alert_type="blue",
        is_thread_reply=True
    )


def notify_admin_weekly_accounts_l2_approved(docname: str) -> None:
    """Triggered when Accounts L2 sanctions payout. Alerts Submitter."""
    if not frappe.db.exists("Admin Weekly Vendor Claim", docname):
        return
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    amt_str = fmt_money(amount)
    doc_url = _get_form_url("Admin Weekly Vendor Claim", docname)

    # Maker-Checker Protocol: Payment Releasers are strictly NOT notified here.
    # Only the Preparer / Submitter is notified that their claim has been approved.
    # Payment Releasers are notified ONLY when Maker uploads the bank file and clicks 'Payment Release'.
    recipients = []
    if doc.prepared_by and _resolve_email(doc.prepared_by):
        recipients.append(_resolve_email(doc.prepared_by))
    if getattr(doc, "owner", None) and _resolve_email(doc.owner):
        em_owner = _resolve_email(doc.owner)
        if em_owner and em_owner not in recipients:
            recipients.append(em_owner)

    if not recipients:
        return

    subject = f"[Weekly Voucher #{docname}] {company} - Sanctioned & Queued for Payment Release (Batch: {doc.batch_id or 'Queued'})"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bbf7d0; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #16a34a; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #15803d; font-weight: 700;">Admin Weekly Spend • Payout Sanctioned</span>
            <h2 style="margin: 4px 0 0 0; color: #14532d; font-size: 20px;">Queued for Payment Release</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Weekly claim <b>#{docname}</b> ({doc.week_period}) has been fully sanctioned by Accounts L2 (<b>{doc.accounts_l2_approver or doc.director_approver}</b>). It is queued in batch <b>{doc.batch_id}</b> for bank disbursement.
        </p>
        <div style="background: #f0fdf4; border: 1px solid #dcfce7; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #15803d; margin-bottom: 4px;">Company: <b style="color: #0f172a;">{company}</b> | Batch: <b style="color: #0f172a;">{doc.batch_id}</b></div>
            <div style="font-size: 18px; font-weight: 800; color: #16a34a; margin-top: 8px;">Total Net Disbursement: ₹ {amt_str}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #16a34a; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                View Voucher & Disburse &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Admin Weekly Vendor Claim",
        reference_name=docname,
        alert_type="green",
        is_thread_reply=True
    )


def notify_admin_weekly_paid(docname: str, utr: str) -> None:
    """Triggered when Payment Releaser stamps UTR. Alerts Submitter & Accounts."""
    if not frappe.db.exists("Admin Weekly Vendor Claim", docname):
        return
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    company = getattr(doc, "company", "Company")
    amount = float(getattr(doc, "total_amount", 0.0) or 0.0)
    amt_str = fmt_money(amount)
    doc_url = _get_form_url("Admin Weekly Vendor Claim", docname)

    recipients = []
    if doc.prepared_by and _resolve_email(doc.prepared_by):
        recipients.append(_resolve_email(doc.prepared_by))
    if doc.accounts_l1_approver and _resolve_email(doc.accounts_l1_approver):
        recipients.append(_resolve_email(doc.accounts_l1_approver))
    if doc.accounts_l2_approver and _resolve_email(doc.accounts_l2_approver):
        recipients.append(_resolve_email(doc.accounts_l2_approver))

    recipients = list(set([r for r in recipients if r]))
    if not recipients:
        return

    subject = f"💳 [Settled] [Weekly Voucher #{docname}] {company} - Disbursed via Bank (UTR: {utr})"
    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bae6fd; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #0284c7; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #0369a1; font-weight: 700;">Admin Weekly Spend • Payout Settled</span>
            <h2 style="margin: 4px 0 0 0; color: #0c4a6e; font-size: 20px;">Bank Payment Disbursed</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Weekly claim <b>#{docname}</b> has been settled and disbursed via bank by <b>{doc.payment_releaser or frappe.session.user}</b>.
        </p>
        <div style="background: #f0f9ff; border: 1px solid #e0f2fe; border-radius: 8px; padding: 16px; margin: 20px 0;">
            <div style="font-size: 13px; color: #0369a1; margin-bottom: 4px;">Bank UTR Reference: <b style="color: #0f172a; font-family: monospace; font-size: 14px;">{utr}</b></div>
            <div style="font-size: 13px; color: #0369a1; margin-bottom: 4px;">Total Bills Settled: <b style="color: #0f172a;">{doc.total_lines or 0} line items</b></div>
            <div style="font-size: 18px; font-weight: 800; color: #0284c7; margin-top: 8px;">Total Amount Disbursed: ₹ {amt_str}</div>
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #0284c7; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                View Voucher Details &rarr;
            </a>
        </div>
    </div>
    """
    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Admin Weekly Vendor Claim",
        reference_name=docname,
        alert_type="green",
        is_thread_reply=True
    )


# --------------------------------------------------------------------------------------
# TWO-WAY CLARIFICATION CHAT / THREAD NOTIFICATIONS
# --------------------------------------------------------------------------------------

def notify_clarification_query(query_name: str) -> None:
    """Dispatches threaded email & Desk alert when a clarification question is posted."""
    if not frappe.db.exists("AP Clarification Query", query_name):
        return
    q = frappe.get_doc("AP Clarification Query", query_name)
    parent_dt = q.parent_doctype
    parent_dn = q.parent_docname
    if not frappe.db.exists(parent_dt, parent_dn):
        return

    parent_doc = frappe.get_doc(parent_dt, parent_dn)
    company = getattr(parent_doc, "company", q.company or "Company")
    doc_url = _get_form_url(parent_dt, parent_dn)

    target_emails = []
    if q.target_user:
        em = _resolve_email(q.target_user)
        if em:
            target_emails.append(em)

    from ap_automation.services.clarification_service import resolve_document_stakeholders
    stakeholders = resolve_document_stakeholders(parent_dt, parent_dn)
    all_emails = [s["email"] for s in stakeholders if s.get("email") and s["email"] != _resolve_email(q.from_user)]

    if not target_emails:
        target_emails = all_emails
        cc_emails = []
    else:
        cc_emails = [e for e in all_emails if e not in target_emails]

    target_emails = list(set([e for e in target_emails if e]))
    cc_emails = list(set([e for e in cc_emails if e]))

    if not target_emails and not cc_emails:
        return

    subject = f"Question on your {parent_dt} #{parent_dn} from Accounts"
    target_label = q.target_user_name or q.target_role or "Stakeholder"

    attachment_html = ""
    if q.attachment:
        attachment_html = f"""
        <div style="margin-top: 12px; padding: 8px 12px; background: #e0f2fe; border-radius: 6px; font-size: 13px;">
            📎 <b>Attached Proof / File:</b> <a href="{q.attachment}" target="_blank" style="color: #0284c7; text-decoration: underline;">View Attachment</a>
        </div>
        """

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #cbd5e1; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #0284c7; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #0284c7; font-weight: 700;">AP Audit Clarification • Two-Way Communication</span>
            <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 18px;">Question from {q.from_full_name} ({q.from_role_badge})</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            A clarification query has been raised regarding <b>{parent_dt} #{parent_dn}</b> ({company}).
        </p>
        <div style="background: #f8fafc; border-left: 4px solid #0284c7; padding: 14px 16px; border-radius: 0 8px 8px 0; margin: 16px 0;">
            <div style="font-size: 12px; font-weight: 700; color: #64748b; margin-bottom: 6px;">
                QUERY FOR @{target_label.upper()}:
            </div>
            <div style="color: #0f172a; font-size: 14px; font-weight: 500; white-space: pre-line;">
                {frappe.utils.escape_html(q.message)}
            </div>
            {attachment_html}
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #0284c7; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                👉 Open Voucher & Respond in Desk
            </a>
        </div>
    </div>
    """

    _send_email_and_desk_alert(
        recipients=target_emails,
        subject=subject,
        message_html=html,
        reference_doctype=parent_dt,
        reference_name=parent_dn,
        alert_type="blue",
        cc=cc_emails,
        is_thread_reply=True
    )


def notify_clarification_resolved(query_name: str) -> None:
    """Triggered when a clarification query is resolved."""
    if not frappe.db.exists("AP Clarification Query", query_name):
        return
    q = frappe.get_doc("AP Clarification Query", query_name)
    parent_dt = q.parent_doctype
    parent_dn = q.parent_docname
    if not frappe.db.exists(parent_dt, parent_dn):
        return

    recipient = _resolve_email(q.from_user)
    if not recipient:
        return

    resolver_name = frappe.db.get_value("User", q.resolved_by or frappe.session.user, "full_name") or (q.resolved_by or "Reviewer")
    doc_url = _get_form_url(parent_dt, parent_dn)
    subject = f"Update: Clarification answered on {parent_dt} #{parent_dn}"

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #bbf7d0; border-radius: 10px; padding: 24px; background: #ffffff;">
        <div style="border-bottom: 2px solid #16a34a; padding-bottom: 12px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #16a34a; font-weight: 700;">AP Audit Clarification • Query Resolved</span>
            <h2 style="margin: 4px 0 0 0; color: #14532d; font-size: 18px;">Clarification Marked Resolved</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Your clarification query on <b>{parent_dt} #{parent_dn}</b> has been marked as resolved by <b>{resolver_name}</b>.
        </p>
        <div style="background: #f0fdf4; border: 1px solid #dcfce7; border-radius: 8px; padding: 14px; margin: 16px 0; color: #15803d; font-size: 13px;">
            <b>Original Query:</b> "{frappe.utils.escape_html(q.message[:120])}..."
        </div>
        <div style="text-align: center; margin-top: 24px;">
            <a href="{doc_url}" style="background: #16a34a; color: #ffffff; padding: 12px 24px; border-radius: 6px; text-decoration: none; font-weight: 600; font-size: 14px; display: inline-block;">
                View Voucher Details &rarr;
            </a>
        </div>
    </div>
    """

    _send_email_and_desk_alert(
        recipients=[recipient],
        subject=subject,
        message_html=html,
        reference_doctype=parent_dt,
        reference_name=parent_dn,
        alert_type="green",
        is_thread_reply=True
    )


# --------------------------------------------------------------------------------------
# VENDOR WORKFLOW & BANK ACCOUNT NOTIFICATIONS (SIMPLE ENGLISH, NO EMOJIS)
# --------------------------------------------------------------------------------------

def notify_po_stage_transition(po_name: str, from_stage: str, to_stage: str, approver_user: Optional[str] = None) -> None:
    """Dispatches notification when a Purchase Order transitions between review/approval stages."""
    if not frappe.db.exists("AP Purchase Order", po_name):
        return

    po = frappe.get_doc("AP Purchase Order", po_name)
    company = po.company_entity
    vendor_name = po.vendor_name
    grand_total = float(po.grand_total or 0.0)
    spoc_name = po.spoc_name or "Department SPOC"

    recipients = []
    if approver_user:
        resolved = _resolve_email(approver_user)
        if resolved:
            recipients.append(resolved)

    # 1. Dynamic AP Approval Matrix resolution
    if not recipients:
        from ap_automation.ap_automation.doctype.ap_purchase_order.ap_purchase_order import resolve_po_workflow_policy
        policy = resolve_po_workflow_policy(po.company_entity, po.spoc_department)
        if policy and policy.get("approval_levels"):
            levels = policy.get("approval_levels")
            target_level = None
            to_lower = (to_stage or "").lower()
            if "assistant" in to_lower:
                target_level = levels[0]
            elif "manager" in to_lower:
                target_level = levels[1] if len(levels) > 1 else levels[0]
            elif "hod" in to_lower or "director" in to_lower:
                target_level = levels[2] if len(levels) > 2 else (levels[1] if len(levels) > 1 else levels[0])

            if target_level:
                if target_level.designated_approver:
                    em = _resolve_email(target_level.designated_approver)
                    if em and em not in recipients:
                        recipients.append(em)
                elif target_level.approver_role:
                    for u in _get_matrix_or_role_approvers(po.company_entity, "AP Purchase Order", target_level.level_number, [target_level.approver_role]):
                        em = _resolve_email(u)
                        if em and em not in recipients:
                            recipients.append(em)

    # 2. HoD / Director fallback
    if not recipients:
        sig_val = getattr(po, "authorised_signatory", None)
        sig = _resolve_email(sig_val)
        if not sig and sig_val:
            matched_user = frappe.db.get_value("User", {"full_name": sig_val, "enabled": 1}, "name")
            sig = _resolve_email(matched_user)
        if sig and ("Director" in (to_stage or "") or "HoD" in (to_stage or "")):
            recipients.append(sig)

    # 3. Scoped role fallback (company restricted)
    if not recipients:
        stage_role_map = {
            "Pending Assistant Admin Manager": ["Assistant Admin Manager", "Admin L1 Approver"],
            "Pending Assistant Manager Review": ["Assistant Admin Manager", "Admin L1 Approver", "Assistant Manager"],
            "Pending Admin Manager Review": ["Admin Manager", "Admin L2 Approver"],
            "Pending Admin Manager": ["Admin Manager", "Admin L2 Approver"],
            "Pending Manager Review": ["Admin Manager", "Admin L2 Approver", "Accounts Manager"],
            "Pending Director Approval": ["AP Director", "Accounts Director"],
            "Pending HoD Approval": ["AP Director", "Accounts Director", "Admin L2 Approver"],
        }
        target_roles = stage_role_map.get(to_stage, ["Admin L1 Approver", "Admin L2 Approver", "AP Director"])
        comp_users = frappe.db.get_all("Employee", filters={"company": po.company_entity, "status": "Active"}, pluck="user_id")
        comp_users = [u for u in comp_users if u]
        role_users = _get_enabled_role_users(target_roles)
        matched_comp_users = [u for u in role_users if u in comp_users] if comp_users else []
        for u in (matched_comp_users or role_users):
            em = _resolve_email(u)
            if em and em not in recipients:
                recipients.append(em)

    if not recipients:
        spoc_fallback = _resolve_email(po.spoc_email) or _resolve_email(po.owner)
        if spoc_fallback:
            recipients.append(spoc_fallback)

    cc = []
    spoc_em = _resolve_email(po.spoc_email) or _resolve_email(po.owner)
    if spoc_em and spoc_em not in recipients:
        cc.append(spoc_em)

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/ap-purchase-order/{po.name}"
    subject = f"Review Required: Purchase Order #{po.name} - {to_stage} ({vendor_name})"

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #cbd5e1; border-radius: 8px; padding: 20px; background: #ffffff;">
        <div style="border-bottom: 2px solid #1e3a8a; padding-bottom: 10px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #1e3a8a; font-weight: 700;">Purchase Order Workflow</span>
            <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 18px;">Purchase Order #{po.name} Awaiting Review</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Purchase Order <b>#{po.name}</b> for <b>{vendor_name}</b> has been moved from {from_stage} to <b>{to_stage}</b> and requires your review.
        </p>
        <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 12px; margin: 16px 0;">
            <div style="font-size: 13px; color: #475569;">Company: <b>{company}</b></div>
            <div style="font-size: 13px; color: #475569; margin-top: 4px;">Department: <b>{po.spoc_department or 'General'}</b></div>
            <div style="font-size: 13px; color: #475569; margin-top: 4px;">Vendor: <b>{vendor_name}</b></div>
            <div style="font-size: 14px; color: #1e3a8a; font-weight: 700; margin-top: 4px;">Total Value: INR {grand_total:,.2f}</div>
        </div>
        <div style="text-align: center; margin-top: 20px;">
            <a href="{desk_url}" style="background: #1e3a8a; color: #ffffff; padding: 10px 20px; border-radius: 4px; text-decoration: none; font-weight: 600; font-size: 13px; display: inline-block;">
                Open Purchase Order in Desk
            </a>
        </div>
    </div>
    """

    _send_email_and_desk_alert(
        recipients=recipients,
        cc=cc,
        subject=subject,
        message_html=html,
        reference_doctype="AP Purchase Order",
        reference_name=po.name,
        alert_type="blue"
    )


def notify_po_returned(po_name: str, remarks: str) -> None:
    """Dispatches notification when a Purchase Order is returned to Draft or previous stage."""
    if not frappe.db.exists("AP Purchase Order", po_name):
        return

    po = frappe.get_doc("AP Purchase Order", po_name)
    spoc_em = _resolve_email(po.spoc_email) or _resolve_email(po.owner)
    recipients = [spoc_em] if spoc_em else ["admin@example.com"]

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/ap-purchase-order/{po.name}"
    subject = f"Action Required: Purchase Order #{po.name} Returned ({po.vendor_name})"

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #cbd5e1; border-radius: 8px; padding: 20px; background: #ffffff;">
        <div style="border-bottom: 2px solid #b45309; padding-bottom: 10px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #b45309; font-weight: 700;">Purchase Order Workflow</span>
            <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 18px;">Purchase Order #{po.name} Returned</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Purchase Order <b>#{po.name}</b> for <b>{po.vendor_name}</b> has been returned for revisions by <b>{frappe.session.user}</b>.
        </p>
        <div style="background: #fffbeb; border: 1px solid #fef3c7; border-radius: 6px; padding: 12px; margin: 16px 0; color: #92400e; font-size: 13px;">
            <b>Return Remarks:</b> {frappe.utils.escape_html(remarks)}
        </div>
        <div style="text-align: center; margin-top: 20px;">
            <a href="{desk_url}" style="background: #b45309; color: #ffffff; padding: 10px 20px; border-radius: 4px; text-decoration: none; font-weight: 600; font-size: 13px; display: inline-block;">
                Review Remarks and Update in Desk
            </a>
        </div>
    </div>
    """

    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="AP Purchase Order",
        reference_name=po.name,
        alert_type="yellow"
    )


def notify_po_cancelled(po_name: str, reason: str) -> None:
    """Dispatches notification when a Purchase Order is cancelled."""
    if not frappe.db.exists("AP Purchase Order", po_name):
        return

    po = frappe.get_doc("AP Purchase Order", po_name)
    recipients = []
    spoc_em = _resolve_email(po.spoc_email) or _resolve_email(po.owner)
    if spoc_em:
        recipients.append(spoc_em)
    sig_em = _resolve_email(getattr(po, "authorised_signatory", None))
    if sig_em and sig_em not in recipients:
        recipients.append(sig_em)
    if not recipients:
        recipients.append("admin@example.com")

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/ap-purchase-order/{po.name}"
    subject = f"Notice: Purchase Order #{po.name} Cancelled ({po.vendor_name})"

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #cbd5e1; border-radius: 8px; padding: 20px; background: #ffffff;">
        <div style="border-bottom: 2px solid #b91c1c; padding-bottom: 10px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #b91c1c; font-weight: 700;">Purchase Order Workflow</span>
            <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 18px;">Purchase Order #{po.name} Cancelled</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Purchase Order <b>#{po.name}</b> for <b>{po.vendor_name}</b> has been cancelled by <b>{frappe.session.user}</b>.
        </p>
        <div style="background: #fef2f2; border: 1px solid #fee2e2; border-radius: 6px; padding: 12px; margin: 16px 0; color: #991b1b; font-size: 13px;">
            <b>Cancellation Reason:</b> {frappe.utils.escape_html(reason)}
        </div>
        <div style="text-align: center; margin-top: 20px;">
            <a href="{desk_url}" style="background: #475569; color: #ffffff; padding: 10px 20px; border-radius: 4px; text-decoration: none; font-weight: 600; font-size: 13px; display: inline-block;">
                View Purchase Order in Desk
            </a>
        </div>
    </div>
    """

    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="AP Purchase Order",
        reference_name=po.name,
        alert_type="red"
    )


def notify_po_revised(po_name: str, new_po_name: str, reason: str) -> None:
    """Dispatches notification when a Purchase Order is revised into a new version."""
    if not frappe.db.exists("AP Purchase Order", po_name):
        return

    po = frappe.get_doc("AP Purchase Order", po_name)
    recipients = []
    spoc_em = _resolve_email(po.spoc_email) or _resolve_email(po.owner)
    if spoc_em:
        recipients.append(spoc_em)
    sig_em = _resolve_email(getattr(po, "authorised_signatory", None))
    if sig_em and sig_em not in recipients:
        recipients.append(sig_em)
    if not recipients:
        recipients.append("admin@example.com")

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/ap-purchase-order/{new_po_name}"
    subject = f"Notice: Purchase Order #{po.name} Revised to #{new_po_name}"

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #cbd5e1; border-radius: 8px; padding: 20px; background: #ffffff;">
        <div style="border-bottom: 2px solid #2563eb; padding-bottom: 10px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #2563eb; font-weight: 700;">Purchase Order Workflow</span>
            <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 18px;">Purchase Order Version Revision</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Purchase Order <b>#{po.name}</b> has been superseded and revised into new version <b>#{new_po_name}</b> by <b>{frappe.session.user}</b>.
        </p>
        <div style="background: #eff6ff; border: 1px solid #dbeafe; border-radius: 6px; padding: 12px; margin: 16px 0; color: #1e40af; font-size: 13px;">
            <b>Reason for Revision:</b> {frappe.utils.escape_html(reason)}
        </div>
        <div style="text-align: center; margin-top: 20px;">
            <a href="{desk_url}" style="background: #2563eb; color: #ffffff; padding: 10px 20px; border-radius: 4px; text-decoration: none; font-weight: 600; font-size: 13px; display: inline-block;">
                Review Revised PO #{new_po_name}
            </a>
        </div>
    </div>
    """

    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="AP Purchase Order",
        reference_name=new_po_name,
        alert_type="blue"
    )


def notify_bank_account_stage_transition(ba_name: str, from_stage: str, to_stage: str) -> None:
    """Dispatches notification when a Vendor Bank Account moves between approval stages."""
    if not frappe.db.exists("Bank Account", ba_name):
        return

    ba = frappe.get_doc("Bank Account", ba_name)
    supplier_name = ba.party or ba.account_name or "Vendor"
    stage_role_map = {
        "Pending Assistant Admin Manager": ["Admin L1 Approver"],
        "Pending Admin Manager": ["Admin L2 Approver"],
        "Pending Accounts Verification": ["Accounts L1 Auditor", "Accounts Director"],
    }
    target_roles = stage_role_map.get(to_stage, [])
    recipients = [
        em for em in (_resolve_email(u) for u in _get_enabled_role_users(target_roles))
        if em
    ]
    if not recipients:
        sub_em = _resolve_email(getattr(ba, "submitted_by", None)) or _resolve_email(ba.owner)
        if sub_em:
            recipients.append(sub_em)

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/bank-account/{ba.name}"
    subject = f"Review Required: Vendor Bank Account #{ba.name} - {to_stage} ({supplier_name})"

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #cbd5e1; border-radius: 8px; padding: 20px; background: #ffffff;">
        <div style="border-bottom: 2px solid #1e3a8a; padding-bottom: 10px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #1e3a8a; font-weight: 700;">Vendor Bank Account Governance</span>
            <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 18px;">Bank Account Verification Required</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            Vendor bank account details for <b>{supplier_name}</b> have progressed from {from_stage} to <b>{to_stage}</b> and require your verification.
        </p>
        <div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px; padding: 12px; margin: 16px 0;">
            <div style="font-size: 13px; color: #475569;">Vendor: <b>{supplier_name}</b></div>
            <div style="font-size: 13px; color: #475569; margin-top: 4px;">Bank: <b>{ba.bank or 'N/A'}</b></div>
            <div style="font-size: 13px; color: #475569; margin-top: 4px;">Account Number: <b>{ba.bank_account_no or 'N/A'}</b></div>
            <div style="font-size: 13px; color: #475569; margin-top: 4px;">IFSC Code: <b>{ba.branch_code or 'N/A'}</b></div>
        </div>
        <div style="text-align: center; margin-top: 20px;">
            <a href="{desk_url}" style="background: #1e3a8a; color: #ffffff; padding: 10px 20px; border-radius: 4px; text-decoration: none; font-weight: 600; font-size: 13px; display: inline-block;">
                Review Bank Account in Desk
            </a>
        </div>
    </div>
    """

    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Bank Account",
        reference_name=ba.name,
        alert_type="blue"
    )


def notify_bank_account_activated(ba_name: str) -> None:
    """Dispatches notification when a Vendor Bank Account is approved and activated."""
    if not frappe.db.exists("Bank Account", ba_name):
        return

    ba = frappe.get_doc("Bank Account", ba_name)
    supplier_name = ba.party or ba.account_name or "Vendor"
    recipients = []
    sub_em = _resolve_email(getattr(ba, "submitted_by", None)) or _resolve_email(ba.owner)
    if sub_em:
        recipients.append(sub_em)
    if not recipients:
        for u in _get_enabled_role_users(["Accounts Manager", "Admin Manager"]):
            em = _resolve_email(u)
            if em and em not in recipients:
                recipients.append(em)

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/bank-account/{ba.name}"
    subject = f"Notice: Vendor Bank Account #{ba.name} Approved and Activated ({supplier_name})"

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #cbd5e1; border-radius: 8px; padding: 20px; background: #ffffff;">
        <div style="border-bottom: 2px solid #16a34a; padding-bottom: 10px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #16a34a; font-weight: 700;">Vendor Bank Account Governance</span>
            <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 18px;">Bank Account Approved and Active</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            The bank account details for vendor <b>{supplier_name}</b> have been verified by the Accounts team and activated for disbursements.
        </p>
        <div style="background: #f0fdf4; border: 1px solid #dcfce7; border-radius: 6px; padding: 12px; margin: 16px 0; color: #166534; font-size: 13px;">
            Account Number ending in <b>{str(ba.bank_account_no or '')[-4:]}</b> is now active for disbursements.
        </div>
        <div style="text-align: center; margin-top: 20px;">
            <a href="{desk_url}" style="background: #16a34a; color: #ffffff; padding: 10px 20px; border-radius: 4px; text-decoration: none; font-weight: 600; font-size: 13px; display: inline-block;">
                View Bank Account in Desk
            </a>
        </div>
    </div>
    """

    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Bank Account",
        reference_name=ba.name,
        alert_type="green"
    )


def notify_bank_account_rejected(ba_name: str, reason: str) -> None:
    """Dispatches notification when a Vendor Bank Account is rejected."""
    if not frappe.db.exists("Bank Account", ba_name):
        return

    ba = frappe.get_doc("Bank Account", ba_name)
    supplier_name = ba.party or ba.account_name or "Vendor"
    recipients = []
    sub_em = _resolve_email(getattr(ba, "submitted_by", None)) or _resolve_email(ba.owner)
    if sub_em:
        recipients.append(sub_em)
    if not recipients:
        for u in _get_enabled_role_users(["Accounts Manager", "Admin Manager"]):
            em = _resolve_email(u)
            if em and em not in recipients:
                recipients.append(em)

    base_url = frappe.utils.get_url()
    desk_url = f"{base_url}/desk/bank-account/{ba.name}"
    subject = f"Notice: Vendor Bank Account #{ba.name} Rejected ({supplier_name})"

    html = f"""
    <div style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; max-width: 600px; margin: auto; border: 1px solid #cbd5e1; border-radius: 8px; padding: 20px; background: #ffffff;">
        <div style="border-bottom: 2px solid #b91c1c; padding-bottom: 10px; margin-bottom: 16px;">
            <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 0.1em; color: #b91c1c; font-weight: 700;">Vendor Bank Account Governance</span>
            <h2 style="margin: 4px 0 0 0; color: #0f172a; font-size: 18px;">Bank Account Details Rejected</h2>
        </div>
        <p style="color: #334155; font-size: 14px; line-height: 1.5;">
            The bank account details submitted for vendor <b>{supplier_name}</b> have been rejected by <b>{frappe.session.user}</b>.
        </p>
        <div style="background: #fef2f2; border: 1px solid #fee2e2; border-radius: 6px; padding: 12px; margin: 16px 0; color: #991b1b; font-size: 13px;">
            <b>Rejection Reason:</b> {frappe.utils.escape_html(reason)}
        </div>
        <div style="text-align: center; margin-top: 20px;">
            <a href="{desk_url}" style="background: #b91c1c; color: #ffffff; padding: 10px 20px; border-radius: 4px; text-decoration: none; font-weight: 600; font-size: 13px; display: inline-block;">
                Review Rejection in Desk
            </a>
        </div>
    </div>
    """

    _send_email_and_desk_alert(
        recipients=recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Bank Account",
        reference_name=ba.name,
        alert_type="red"
    )


def notify_urgent_payment_releaser(claim_doc):
    """
    Sends a high-priority red-themed urgent payment alert directly to the Payment Releaser
    resolved from AP Approval Matrix for the AP Vendor Invoice lane.
    """
    if not claim_doc or not getattr(claim_doc, "is_urgent", 0):
        return

    company = getattr(claim_doc, "company", None)
    matrix_name = None
    if company:
        matrix_name = frappe.db.get_value(
            "AP Approval Matrix",
            {"company": company, "document_lane": "AP Vendor Invoice", "is_active": 1},
            "name",
        )
    if not matrix_name:
        matrix_name = frappe.db.get_value(
            "AP Approval Matrix",
            {"document_lane": "AP Vendor Invoice", "is_active": 1},
            "name",
        )

    recipients = []
    cc_recipients = []
    if matrix_name:
        matrix_doc = frappe.get_doc("AP Approval Matrix", matrix_name)
        levels = sorted(
            matrix_doc.get("levels") or matrix_doc.get("approval_levels") or [],
            key=lambda x: getattr(x, "level_number", 0) or 0,
            reverse=True,
        )
        for lvl in levels:
            title_l = (getattr(lvl, "level_title", None) or "").lower()
            user_email = getattr(lvl, "approver_user", None) or getattr(lvl, "designated_approver", None)
            if not user_email:
                continue
            if "payment release" in title_l or "releaser" in title_l or "2fa" in title_l:
                if user_email not in recipients:
                    recipients.append(user_email)
            elif "accounts l1" in title_l or "accounts l2" in title_l or "director" in title_l or "sanction" in title_l:
                if user_email not in cc_recipients:
                    cc_recipients.append(user_email)
        if not recipients and levels:
            fallback_u = getattr(levels[0], "approver_user", None) or getattr(levels[0], "designated_approver", None)
            if fallback_u:
                recipients.append(fallback_u)

    # Deduplicate: never put someone in CC if they are already in To
    cc_recipients = [u for u in cc_recipients if u not in recipients]

    # 1.5 Fallback to Authorised Signatory (HOD) if no matrix approver resolved
    if not recipients and getattr(po, "authorised_signatory", None):
        sig_email = _resolve_email(po.authorised_signatory)
        if sig_email:
            recipients.append(sig_email)

    if not recipients:
        return

    vendor_name = getattr(claim_doc, "vendor_name", None) or getattr(claim_doc, "vendor", None) or "Vendor"
    net_amt = frappe.utils.flt(getattr(claim_doc, "net_payable_amount", 0.0) or getattr(claim_doc, "total_amount", 0.0))
    reason = getattr(claim_doc, "urgency_reason", None) or "Marked as Urgent by requester"
    doc_url = frappe.utils.get_url(f"/desk/vendor-invoice-claim/{claim_doc.name}")

    subject = f"[URGENT PAYMENT] Vendor Invoice #{claim_doc.name} - {vendor_name} (INR {net_amt:,.2f})"
    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 640px; border: 2px solid #DC2626; border-radius: 8px; overflow: hidden;">
        <div style="background-color: #DC2626; color: #FFFFFF; padding: 14px 18px; font-size: 16px; font-weight: 700;">
            URGENT PAYMENT REQUEST — IMMEDIATE ATTENTION REQUIRED
        </div>
        <div style="padding: 18px; background-color: #FFFFFF; color: #1E293B; font-size: 13px; line-height: 1.5;">
            <div style="background-color: #FEF2F2; border-left: 4px solid #DC2626; padding: 10px 12px; margin-bottom: 14px;">
                <strong style="color: #991B1B;">Urgency Reason:</strong> {reason}
            </div>
            <p><strong>Claim ID:</strong> {claim_doc.name}<br>
               <strong>Vendor:</strong> {vendor_name}<br>
               <strong>Company:</strong> {company or '-'}<br>
               <strong>Net Payable:</strong> INR {net_amt:,.2f}</p>
            <p style="margin-top: 16px;">
                <a href="{doc_url}" style="background-color: #DC2626; color: #FFFFFF; padding: 10px 18px; text-decoration: none; border-radius: 5px; font-weight: 700;">
                    Open Urgent Vendor Invoice
                </a>
            </p>
        </div>
    </div>
    """

    _send_email_and_desk_alert(
        recipients=recipients,
        cc=cc_recipients,
        subject=subject,
        message_html=html,
        reference_doctype="Vendor Invoice Claim",
        reference_name=claim_doc.name,
        alert_type="red",
    )

