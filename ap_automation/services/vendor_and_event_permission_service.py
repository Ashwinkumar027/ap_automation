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


def _get_po_matrix_scopes_for_user(user: str) -> list:
    """
    Returns active AP Approval Matrix scopes (company, department, allowed_statuses)
    for AP Purchase Order where the given user is a designated_approver or holds approver_role.
    Strictly enforces Matrix Company + Department scope so approvers only see POs in their configured scope.
    """
    if not user or not frappe.db.exists("DocType", "AP Approval Matrix"):
        return []
    user_roles = set(frappe.get_roles(user))
    rows = frappe.db.sql("""
        SELECT m.company, m.department, l.level_name, l.designated_approver, l.approver_role
        FROM `tabAP Approval Matrix` m
        JOIN `tabAP Approval Level Rule` l ON l.parent = m.name
        WHERE m.is_active = 1
          AND m.document_lane = 'AP Purchase Order'
    """, as_dict=True)

    scopes = []
    for r in rows:
        is_match = (r.designated_approver == user) or (r.approver_role and r.approver_role in user_roles)
        if not is_match:
            continue
        lvl = (r.level_name or "").lower()
        if "assistant" in lvl:
            statuses = ["Pending Assistant Manager Review"]
        elif "manager" in lvl or "l2" in lvl or "admin" in lvl:
            statuses = ["Pending Admin Manager Review", "Pending Manager Review"]
        else:
            statuses = ["Pending HoD Approval", "Pending Assistant Manager Review", "Pending Admin Manager Review", "Pending Manager Review"]
        scopes.append({
            "company": (r.company or "").strip(),
            "department": (r.department or "").strip(),
            "statuses": statuses,
        })
    return scopes


def get_ap_purchase_order_permission_query_conditions(user: Optional[str] = None) -> str:
    """
    Accounts L1 Auditor, Accounts Director, and Payment Releaser see ALL AP Purchase Orders.
    Matrix Approvers see ONLY POs matching their AP Approval Matrix Company + Department + Stage.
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

    for sc in _get_po_matrix_scopes_for_user(user):
        parts = []
        if sc["company"]:
            parts.append(f"`tabAP Purchase Order`.`company_entity` = {frappe.db.escape(sc['company'])}")
        if sc["department"]:
            parts.append(f"`tabAP Purchase Order`.`spoc_department` = {frappe.db.escape(sc['department'])}")
        if sc["statuses"]:
            st_list = ", ".join(frappe.db.escape(s) for s in sc["statuses"])
            parts.append(f"`tabAP Purchase Order`.`status` IN ({st_list})")
        if parts:
            clauses.append("(" + " AND ".join(parts) + ")")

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

    doc_comp = (getattr(doc, "company_entity", "") or "").strip()
    doc_dept = (getattr(doc, "spoc_department", "") or "").strip()
    doc_status = (getattr(doc, "status", "") or "").strip()

    for sc in _get_po_matrix_scopes_for_user(user):
        if sc["company"] and sc["company"] != doc_comp:
            continue
        if sc["department"] and sc["department"] != doc_dept:
            continue
        if sc["statuses"] and doc_status not in sc["statuses"]:
            continue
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


# ==============================================================================
# 3. BANK ACCOUNT CROSS-COMPANY PERMISSION HOOKS (ACCOUNTS / ADMIN APPROVERS)
# ==============================================================================

def get_bank_account_permission_query_conditions(user: Optional[str] = None) -> str:
    """
    Accounts L1 Auditor, Accounts Director, Payment Releaser, and Admin L1/L2 approvers
    see ALL Bank Account records across all companies (even when they have an HRMS Company User Permission).
    Other users remain restricted to their permitted companies or records they own.
    """
    if not user:
        user = frappe.session.user

    if is_vendor_team_or_accounts_user(user):
        return ""

    # Respect HRMS Company User Permissions for non-AP/non-Accounts users
    user_companies = frappe.get_all(
        "User Permission",
        filters={"user": user, "allow": "Company"},
        pluck="for_value",
    )
    if user_companies:
        comp_list = ", ".join(frappe.db.escape(c) for c in user_companies)
        escaped_user = frappe.db.escape(user)
        return f"(`tabBank Account`.`company` IN ({comp_list}) OR IFNULL(`tabBank Account`.`company`, '') = '' OR `tabBank Account`.`owner` = {escaped_user})"

    return ""


def has_bank_account_permission(doc, user: Optional[str] = None, ptype: str = "read") -> Optional[bool]:
    if not user:
        user = frappe.session.user
    if not doc or isinstance(doc, str):
        return None

    if is_vendor_team_or_accounts_user(user):
        return True

    user_companies = frappe.get_all(
        "User Permission",
        filters={"user": user, "allow": "Company"},
        pluck="for_value",
    )
    if user_companies:
        doc_comp = getattr(doc, "company", None) or ""
        if doc_comp and doc_comp not in user_companies and getattr(doc, "owner", None) != user:
            return False

    return True
