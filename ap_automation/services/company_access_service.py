from typing import Any, Dict, List, Optional, Tuple
import frappe


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def get_all_ap_companies(
    doctype: str,
    txt: str,
    searchfield: str,
    start: int,
    page_len: int,
    filters: Optional[Dict[str, Any]] = None,
) -> List[Tuple[str, str]]:
    """
    Cross-company AP Automation Link Query for Company / Company Entity dropdowns.
    Allows ANY authenticated employee to select from ALL group companies on AP forms
    while preserving strict single-company HRMS User Permissions on all HRMS DocTypes.
    """
    if frappe.session.user == "Guest":
        return []

    like_txt = f"%{(txt or '').strip()}%"
    return frappe.db.sql(
        """
        SELECT name, abbr
        FROM `tabCompany`
        WHERE (name LIKE %(txt)s OR IFNULL(abbr, '') LIKE %(txt)s)
        ORDER BY
            CASE WHEN name LIKE %(prefix)s THEN 0 ELSE 1 END,
            name ASC
        LIMIT %(page_len)s OFFSET %(start)s
        """,
        {
            "txt": like_txt,
            "prefix": f"{(txt or '').strip()}%",
            "page_len": int(page_len or 20),
            "start": int(start or 0),
        },
    )


@frappe.whitelist()
def get_ap_company_metadata(company_name: str) -> Dict[str, Any]:
    """
    Safely fetches non-sensitive AP metadata (abbr, PO signatory names/designations)
    for any group company without being blocked by single-company HRMS User Permissions.
    """
    if frappe.session.user == "Guest" or not company_name:
        return {}
    if not frappe.db.exists("Company", company_name):
        return {}

    fields = ["name", "abbr"]
    for opt in (
        "ap_signatory_name",
        "ap_alternate_name",
        "ap_signatory_designation",
        "ap_alternate_designation",
    ):
        if frappe.db.has_column("Company", opt):
            fields.append(opt)

    return frappe.db.get_value("Company", company_name, fields, as_dict=True) or {}
