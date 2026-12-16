from typing import Optional
import frappe

ACCOUNTS_GLOBAL_ROLES = {
    "System Manager",
    "Administrator",
    "Accounts L1 Auditor",
    "Accounts Director",
    "Accounts Manager",
    "Payment Releaser",
    "AP Director",
}

VENDOR_ADMIN_AND_ACCOUNTS_ROLES = ACCOUNTS_GLOBAL_ROLES.union({
    "Admin Manager",
    "Assistant Admin Manager",
    "Admin L1 Approver",
    "Admin L2 Approver",
    "Receptionist",
    "Purchase User"
})


def is_accounts_user(user: Optional[str] = None) -> bool:
    if not user:
        user = frappe.session.user
    if user == "Administrator":
        return True
    user_roles = set(frappe.get_roles(user))
    if "System Manager" in user_roles:
        return True
    return bool(user_roles.intersection(ACCOUNTS_GLOBAL_ROLES))


def is_vendor_team_or_accounts_user(user: Optional[str] = None) -> bool:
    if not user:
        user = frappe.session.user
    if user == "Administrator":
        return True
    user_roles = set(frappe.get_roles(user))
    if "System Manager" in user_roles:
        return True
    return bool(user_roles.intersection(VENDOR_ADMIN_AND_ACCOUNTS_ROLES))


# ==============================================================================
# 1. LANE 3: VENDOR INVOICE PERMISSION HOOKS
# ==============================================================================

def get_vendor_invoice_permission_query_conditions(user: Optional[str] = None) -> str:
    """
    Accounts L1 Auditor, Accounts Director, and Payment Releaser see ALL vendor invoice claims.
    Other roles (including Receptionist, Admin L1/L2, and Employees) see ONLY claims they created or are assigned to approve.
    """
    if not user:
        user = frappe.session.user

    if is_accounts_user(user):
        return ""

    escaped_user = frappe.db.escape(user)
    return f"""(
        `tabVendor Invoice Claim`.`owner` = {escaped_user}
        OR `tabVendor Invoice Claim`.`designated_approver` = {escaped_user}
        OR `tabVendor Invoice Claim`.`manager_approver` = {escaped_user}
        OR `tabVendor Invoice Claim`.`director_approver` = {escaped_user}
        OR `tabVendor Invoice Claim`.`hod_approver` = {escaped_user}
    )"""


def has_vendor_invoice_permission(doc, user: Optional[str] = None, ptype: str = "read") -> Optional[bool]:
    if not user:
        user = frappe.session.user
    if not doc or isinstance(doc, str):
        return None

    if is_accounts_user(user):
        return True

    # Creator
    if getattr(doc, "owner", None) == user:
        return True

    # Assigned Approver
    for approver_field in ["designated_approver", "manager_approver", "director_approver", "hod_approver"]:
        if getattr(doc, approver_field, None) == user:
            return True

    return False


def get_admin_weekly_vendor_permission_query_conditions(user: Optional[str] = None) -> str:
    """
    Accounts and Admin team members see all Admin Weekly Vendor Claims.
    """
    if not user:
        user = frappe.session.user

    if is_vendor_team_or_accounts_user(user):
        return ""

    escaped_user = frappe.db.escape(user)
    return f"""(
        `tabAdmin Weekly Vendor Claim`.`owner` = {escaped_user}
        OR `tabAdmin Weekly Vendor Claim`.`prepared_by` = {escaped_user}
        OR `tabAdmin Weekly Vendor Claim`.`designated_approver` = {escaped_user}
        OR `tabAdmin Weekly Vendor Claim`.`admin_l1_approver` = {escaped_user}
        OR `tabAdmin Weekly Vendor Claim`.`admin_l2_approver` = {escaped_user}
        OR `tabAdmin Weekly Vendor Claim`.`accounts_l1_approver` = {escaped_user}
        OR `tabAdmin Weekly Vendor Claim`.`accounts_l2_approver` = {escaped_user}
        OR `tabAdmin Weekly Vendor Claim`.`director_approver` = {escaped_user}
        OR `tabAdmin Weekly Vendor Claim`.`payment_releaser` = {escaped_user}
    )"""


def has_admin_weekly_vendor_permission(doc, user: Optional[str] = None, ptype: str = "read") -> Optional[bool]:
    if not user:
        user = frappe.session.user
    if not doc or isinstance(doc, str):
        return None

    if is_vendor_team_or_accounts_user(user):
        return True

    if getattr(doc, "owner", None) == user or getattr(doc, "prepared_by", None) == user:
        return True

    for approver_field in [
        "designated_approver",
        "admin_l1_approver",
        "admin_l2_approver",
        "accounts_l1_approver",
        "accounts_l2_approver",
        "director_approver",
        "payment_releaser"
    ]:
        if getattr(doc, approver_field, None) == user:
            return True

    return False


def get_ap_purchase_order_permission_query_conditions(user: Optional[str] = None) -> str:
    """
    Accounts L1 Auditor, Accounts Director, and Payment Releaser see ALL AP Purchase Orders.
    Admin L1 / L2 Approvers see their own POs PLUS POs pending their Admin L1/L2 review stage.
    Regular employees see ONLY POs they created, where they are SPOC, or assigned signatory.
    """
    if not user:
        user = frappe.session.user

    if is_accounts_user(user):
        return ""

    escaped_user = frappe.db.escape(user)
    clauses = [
        f"`tabAP Purchase Order`.`owner` = {escaped_user}",
        f"`tabAP Purchase Order`.`spoc_user` = {escaped_user}",
        f"`tabAP Purchase Order`.`spoc_email` = {escaped_user}",
        f"`tabAP Purchase Order`.`authorised_signatory` = {escaped_user}",
        f"`tabAP Purchase Order`.`assistant_manager_reviewer` = {escaped_user}",
        f"`tabAP Purchase Order`.`manager_reviewer` = {escaped_user}",
    ]

    user_roles = set(frappe.get_roles(user)) if user else set()
    if user_roles.intersection({"Admin L1 Approver", "Assistant Admin Manager"}):
        clauses.append("`tabAP Purchase Order`.`status` = 'Pending Assistant Manager Review'")
    if user_roles.intersection({"Admin L2 Approver", "Admin Manager"}):
        clauses.append("`tabAP Purchase Order`.`status` IN ('Pending Admin Manager Review', 'Pending Manager Review')")

    return "(" + " OR ".join(clauses) + ")"


def has_ap_purchase_order_permission(doc, user: Optional[str] = None, ptype: str = "read") -> Optional[bool]:
    if not user:
        user = frappe.session.user
    if not doc or isinstance(doc, str):
        return None

    if is_accounts_user(user):
        return True

    if (
        getattr(doc, "owner", None) == user
        or getattr(doc, "spoc_user", None) == user
        or getattr(doc, "spoc_email", None) == user
        or getattr(doc, "authorised_signatory", None) == user
        or getattr(doc, "assistant_manager_reviewer", None) == user
        or getattr(doc, "manager_reviewer", None) == user
    ):
        return True

    user_roles = set(frappe.get_roles(user)) if user else set()
    st = getattr(doc, "status", "") or ""
    if st == "Pending Assistant Manager Review" and user_roles.intersection({"Admin L1 Approver", "Assistant Admin Manager"}):
        return True
    if st in ("Pending Admin Manager Review", "Pending Manager Review") and user_roles.intersection({"Admin L2 Approver", "Admin Manager"}):
        return True

    return False


# ==============================================================================
# 2. LANE 4: EVENT SPENDS PERMISSION HOOKS
# ==============================================================================

def get_event_master_permission_query_conditions(user: Optional[str] = None) -> str:
    """
    Accounts/Finance/Directors see all Event Masters.
    Regular employees/SPOCs see ONLY Event Masters they created or where they are designated Event SPOC.
    """
    if not user:
        user = frappe.session.user

    if is_accounts_user(user):
        return ""

    user_roles = set(frappe.get_roles(user)) if user else set()
    if user_roles.intersection({"Director", "AP Director", "Business Head", "Business Head Approver"}):
        return ""

    escaped_user = frappe.db.escape(user)
    return f"""(
        `tabEvent Master`.`owner` = {escaped_user}
        OR `tabEvent Master`.`event_spoc` = {escaped_user}
    )"""


def has_event_master_permission(doc, user: Optional[str] = None, ptype: str = "read") -> Optional[bool]:
    if not user:
        user = frappe.session.user
    if not doc or isinstance(doc, str):
        return None

    if is_accounts_user(user):
        return True

    user_roles = set(frappe.get_roles(user)) if user else set()
    if user_roles.intersection({"Director", "AP Director", "Business Head", "Business Head Approver"}):
        return True

    return bool(
        getattr(doc, "owner", None) == user
        or getattr(doc, "event_spoc", None) == user
    )


def _is_event_advance_matrix_approver(user: str) -> bool:
    """Checks if user is designated in any active Event Advance Request AP Approval Matrix."""
    if not user or not frappe.db.exists("DocType", "AP Approval Matrix"):
        return False
    rows = frappe.db.sql(
        """
        SELECT r.designated_approver
        FROM `tabAP Approval Level Rule` r
        JOIN `tabAP Approval Matrix` m ON m.name = r.parent
        WHERE m.document_lane = 'Event Advance Request' AND m.is_active = 1
        """,
        as_dict=True,
    )
    return any(r.designated_approver == user for r in rows)


def get_event_advance_permission_query_conditions(user: Optional[str] = None) -> str:
    """
    Accounts team sees ALL Event Advance Requests.
    Directors see all requests pending Director approval or already approved by them.
    SPOCs/Employees ONLY see requests created by themselves or where they are SPOC.
    """
    if not user:
        user = frappe.session.user

    if is_accounts_user(user) or _is_event_advance_matrix_approver(user):
        return ""

    escaped_user = frappe.db.escape(user)
    user_roles = set(frappe.get_roles(user)) if user else set()
    is_director = bool(user_roles.intersection({"Director", "AP Director", "Accounts Director", "Business Head", "Business Head Approver"}))

    if is_director:
        return f"""(
            `tabEvent Advance Request`.`owner` = {escaped_user}
            OR `tabEvent Advance Request`.`spoc` = {escaped_user}
            OR `tabEvent Advance Request`.`status` = 'Pending Director Approval'
            OR `tabEvent Advance Request`.`approved_by_business_head` = {escaped_user}
        )"""

    return f"""(
        `tabEvent Advance Request`.`owner` = {escaped_user}
        OR `tabEvent Advance Request`.`spoc` = {escaped_user}
        OR `tabEvent Advance Request`.`approved_by_business_head` = {escaped_user}
    )"""


def has_event_advance_permission(doc, user: Optional[str] = None, ptype: str = "read") -> Optional[bool]:
    if not user:
        user = frappe.session.user
    if not doc or isinstance(doc, str):
        return None

    if is_accounts_user(user) or _is_event_advance_matrix_approver(user):
        return True

    user_roles = set(frappe.get_roles(user)) if user else set()
    is_director = bool(user_roles.intersection({"Director", "AP Director", "Accounts Director", "Business Head", "Business Head Approver"}))
    if is_director and getattr(doc, "status", "") == "Pending Director Approval":
        return True

    return bool(
        getattr(doc, "owner", None) == user
        or getattr(doc, "spoc", None) == user
        or getattr(doc, "approved_by_business_head", None) == user
    )


def _is_event_expense_matrix_viewer(user: str) -> bool:
    """Returns True if user (or their delegator) is configured on any active Event AP Approval Matrix."""
    if not user:
        return False
    if _is_event_advance_matrix_approver(user):
        return True
    try:
        from ap_automation.services.approval_service import is_user_authorized_approver
        active_matrices = frappe.get_all(
            "AP Approval Matrix",
            filters={"is_active": 1, "document_lane": ["in", ["Event Expense Claim", "Event Advance Request", "Event Advance"]]},
            pluck="name",
        )
        for m_name in active_matrices:
            rows = frappe.get_all(
                "AP Approval Level Rule",
                filters={"parent": m_name, "parenttype": "AP Approval Matrix"},
                pluck="designated_approver",
            )
            for approver in rows:
                if approver and is_user_authorized_approver(approver, user, allow_delegation=True):
                    return True
    except Exception:
        pass
    return False


def get_event_expense_permission_query_conditions(user: Optional[str] = None) -> str:
    if not user:
        user = frappe.session.user

    if is_accounts_user(user) or _is_event_expense_matrix_viewer(user):
        return ""

    escaped_user = frappe.db.escape(user)
    return f"""(
        `tabEvent Expense Claim`.`owner` = {escaped_user}
        OR `tabEvent Expense Claim`.`spoc` = {escaped_user}
    )"""


def has_event_expense_permission(doc, user: Optional[str] = None, ptype: str = "read") -> Optional[bool]:
    if not user:
        user = frappe.session.user
    if not doc or isinstance(doc, str):
        return None

    if is_accounts_user(user) or _is_event_expense_matrix_viewer(user):
        return True

    return bool(
        getattr(doc, "owner", None) == user
        or getattr(doc, "spoc", None) == user
    )


def get_event_settlement_permission_query_conditions(user: Optional[str] = None) -> str:
    if not user:
        user = frappe.session.user

    if is_accounts_user(user):
        return ""

    escaped_user = frappe.db.escape(user)
    return f"""(
        `tabEvent Settlement`.`owner` = {escaped_user}
        OR `tabEvent Settlement`.`spoc` = {escaped_user}
    )"""


def has_event_settlement_permission(doc, user: Optional[str] = None, ptype: str = "read") -> Optional[bool]:
    if not user:
        user = frappe.session.user
    if not doc or isinstance(doc, str):
        return None

    if is_accounts_user(user):
        return True

    return bool(
        getattr(doc, "owner", None) == user
        or getattr(doc, "spoc", None) == user
    )
