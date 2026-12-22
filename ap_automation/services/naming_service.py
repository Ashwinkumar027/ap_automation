# Copyright (c) 2026, Quanti and contributors
# Centralized, human-readable naming engine for AP Automation DocTypes.

import re
import frappe
from frappe.model.naming import make_autoname
from frappe.utils import getdate, nowdate


def get_clean_company_abbr(company_name: str | None) -> str:
    """
    Resolves Company.abbr and sanitizes spaces/parentheses so IDs are clean,
    URL-safe, and never start with a leading dash.
    Examples:
      'ACM' -> 'ACM'
      'AIM LLP' -> 'AIMLLP'
      'AGCMS (IFSC) LLP' -> 'AGCMS'
    """
    abbr = ""
    if company_name:
        abbr = frappe.db.get_value("Company", company_name, "abbr") or ""
        if not abbr:
            # Fallback to initials of company name
            words = re.findall(r"[A-Za-z0-9]+", str(company_name))
            abbr = "".join(w[0].upper() for w in words[:4])

    # Strip parenthetical text like '(IFSC) LLP' -> keep primary code if long
    clean = re.sub(r"\([^)]*\)", "", str(abbr or "")).strip()
    # Remove spaces and non-alphanumeric chars
    clean = re.sub(r"[^A-Za-z0-9]", "", clean).upper()
    if len(clean) > 8 and clean.endswith("LLP"):
        clean = clean[:-3]
    return clean[:10] or "AP"


def _resolve_doc_company(doc) -> str | None:
    company = (
        getattr(doc, "company", None)
        or getattr(doc, "company_entity", None)
    )
    if not company and getattr(doc, "event", None):
        company = frappe.db.get_value("Event Master", doc.event, "company")
    if not company and getattr(doc, "employee", None):
        company = frappe.db.get_value("Employee", doc.employee, "company")
    return company


def make_ap_autoname(
    doc,
    label: str,
    include_employee: bool = False,
    mode: str = "monthly",
    digits: int = 3,
) -> str:
    """
    Generates a clean, per-company, per-module, per-period document ID.
      - Employee modules (include_employee=True):
          ACM0001-Reimb-1226-001  (or CCSPL-C123-Reimb-1226-001 if emp ID lacks company prefix)
          ACM0263-Travel-1226-001
      - Monthly modules (mode="monthly"):
          ACM-VendorInv-1226-001, ACM-PO-1226-001, AAGA-AdminWeekly-1226-001, AIMPL-Event-1226-001
      - Weekly batches (mode="weekly"):
          ACM-ReimbBatch-26W51-01, ACM-VendorBatch-26W51-01
    """
    company = _resolve_doc_company(doc)
    abbr = get_clean_company_abbr(company)

    # Sync company_abbr field if present on the DocType
    if hasattr(doc, "company_abbr") and not getattr(doc, "company_abbr", None):
        doc.company_abbr = abbr

    if include_employee:
        raw_emp = str(getattr(doc, "employee", None) or "").strip()
        clean_emp = re.sub(r"[^A-Za-z0-9]", "", raw_emp).upper()
        if clean_emp:
            # Avoid repeating ACM-ACM0001 when emp ID already starts with company abbr (or 3-char root)
            root = abbr[:3] if len(abbr) >= 3 else abbr
            if clean_emp.startswith(abbr) or (len(root) >= 3 and clean_emp.startswith(root)):
                entity_prefix = clean_emp
            else:
                entity_prefix = f"{abbr}-{clean_emp}"
        else:
            entity_prefix = abbr
    else:
        entity_prefix = abbr

    dt = getdate(
        getattr(doc, "batch_date", None)
        or getattr(doc, "posting_date", None)
        or nowdate()
    )

    if mode == "weekly":
        period = dt.strftime("%yW%W")
    else:
        period = dt.strftime("%m%y")

    hashes = "#" * int(digits)
    return make_autoname(f"{entity_prefix}-{label}-{period}-.{hashes}")
