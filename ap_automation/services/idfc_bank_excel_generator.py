# Copyright (c) 2026, Quanti and contributors
# For license information, please see license.txt

import io
import json
import re
from collections import OrderedDict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

import frappe
from frappe import _
from frappe.utils import flt, formatdate, getdate, nowdate



_BANK_NAME_KEYWORDS = (
    "hdfc", "icici", "sbi", "state bank", "axis", "idfc", "kotak", "canara",
    "iob", "indian overseas", "indian bank", "pnb", "punjab national", "bob",
    "bank of baroda", "bank of india", "yes bank", "indusind", "federal",
    "union bank", "karur", "kvb", "cub", "city union", "rbl", "bandhan",
    "south indian", "central bank", "uco", "idbi", "equitas", "au small",
)


def _is_generic_bank_name(val: Optional[str]) -> bool:
    s = str(val or "").strip().lower()
    if not s:
        return True
    if s in ("hdfc", "icici", "sbi", "axis", "idfc", "kotak", "pnb", "bob", "iob", "cub", "kvb", "rbl", "idbi"):
        return True
    return any(k in s for k in _BANK_NAME_KEYWORDS) and len(s) <= 35


def _resolve_vendor_beneficiary_name(
    bank_beneficiary_name: Optional[str] = None,
    vendor_name: Optional[str] = None,
    vendor_id: Optional[str] = None,
    fallback: str = "VENDOR",
) -> str:
    """Returns Vendor Legal Name (never a bank name like HDFC / ICICI) for IDFC Column A."""
    v_legal = str(vendor_name or "").strip()
    if not v_legal and vendor_id:
        v_legal = str(frappe.db.get_value("Supplier", vendor_id, "supplier_name") or vendor_id).strip()
    if v_legal and not _is_generic_bank_name(v_legal):
        return v_legal
    b_ben = str(bank_beneficiary_name or "").strip()
    if b_ben and not _is_generic_bank_name(b_ben):
        return b_ben
    return v_legal or str(vendor_id or fallback).strip()


def _resolve_spoc_creator_email(doc=None, supplier_id: Optional[str] = None) -> str:
    """Resolves the SPOC / Creator email for vendor payments in IDFC Column I, falling back to Supplier email."""
    candidates = []
    if doc:
        for fld in ("spoc_email", "spoc_user", "owner"):
            val = doc.get(fld) if isinstance(doc, dict) else getattr(doc, fld, None)
            if val:
                candidates.append(str(val).strip())

    for cand in candidates:
        if not cand or cand.lower() in ("administrator", "guest"):
            continue
        if "@" in cand:
            return cand
        u_email = frappe.db.get_value("User", cand, "email")
        if u_email and "@" in str(u_email):
            return str(u_email).strip()

    if supplier_id:
        sup_email = frappe.db.get_value("Supplier", supplier_id, "email_id") or ""
        if sup_email and "@" in str(sup_email):
            return str(sup_email).strip()
    return ""


def _resolve_employee_beneficiary_email(emp_id: Optional[str], doc=None) -> str:
    """Full fallback chain for employee Beneficiary Email ID so Column I is never blank."""
    if doc:
        direct = (doc.get("employee_email") if isinstance(doc, dict) else getattr(doc, "employee_email", None)) or ""
        if direct and "@" in str(direct):
            return str(direct).strip()

    if emp_id:
        emp_info = frappe.db.get_value(
            "Employee",
            emp_id,
            ["prefered_email", "company_email", "personal_email", "user_id"],
            as_dict=True,
        ) or {}
        for k in ("prefered_email", "company_email", "personal_email"):
            v = str(emp_info.get(k) or "").strip()
            if v and "@" in v:
                return v
        uid = str(emp_info.get("user_id") or "").strip()
        if uid and uid.lower() not in ("administrator", "guest"):
            if "@" in uid:
                return uid
            u_em = frappe.db.get_value("User", uid, "email") or ""
            if u_em and "@" in str(u_em):
                return str(u_em).strip()

    if doc:
        is_proxy = int((doc.get("is_proxy_claim") if isinstance(doc, dict) else getattr(doc, "is_proxy_claim", 0)) or 0)
        owner = str((doc.get("owner") if isinstance(doc, dict) else getattr(doc, "owner", "")) or "").strip()
        if not is_proxy and owner and "@" in owner and owner.lower() not in ("administrator", "guest"):
            return owner
    return ""


def get_company_debit_account(company: Optional[str] = None, raise_if_missing: bool = True) -> str:
    """
    Dynamically retrieves the company's IDFC debit account number from database masters
    (zero hardcoded account numbers):
      1. AP IDFC Settings -> IDFC Company Credential (is_active = 1)
      2. ERPNext Bank Account (is_company_account = 1, default first)
    Raises a clear configuration error if missing so ACM's account is never accidentally
    used for another entity.
    """
    if not company:
        if raise_if_missing:
            frappe.throw(
                _("Company is required to resolve the IDFC Debit Account Number. "
                  "Please ensure the document has a Company selected.")
            )
        return ""

    # 1. Check IDFC Company Credential child in AP IDFC Settings
    try:
        cred_acc = frappe.db.get_value(
            "IDFC Company Credential",
            {"company": company, "is_active": 1},
            "debit_account_number"
        )
        if cred_acc:
            clean_cred = str(cred_acc).strip()
            if clean_cred.isdigit() and len(clean_cred) >= 8:
                return clean_cred
    except Exception as e:
        frappe.log_error(f"Error fetching IDFC Company Credential for {company}: {e}")

    # 2. Check ERPNext Company Bank Account (prefer default company bank account)
    try:
        bank_accs = frappe.get_all(
            "Bank Account",
            filters={"company": company, "is_company_account": 1, "disabled": 0},
            fields=["bank_account_no", "is_default"],
            order_by="is_default desc, modified desc",
            limit=5,
        )
        for ba in bank_accs:
            clean_bank = str(ba.get("bank_account_no") or "").strip()
            if clean_bank.isdigit() and len(clean_bank) >= 8:
                return clean_bank
    except Exception as e:
        frappe.log_error(f"Error fetching Company Bank Account for {company}: {e}")

    if raise_if_missing:
        frappe.throw(
            _("IDFC Debit Account Number is not configured for company '{0}'. "
              "Please add it under AP IDFC Settings -> Company Credentials (or Company Bank Account) "
              "before generating the IDFC Bank Disbursal Excel.").format(company)
        )
    return ""


def generate_idfc_bank_excel_bytes(
    payment_rows: List[Dict[str, Any]],
    debit_account_no: str,
    transaction_date_str: Optional[str] = None,
    filename_prefix: str = "IDFC_Bank_Template"
) -> Tuple[str, bytes]:
    """
    Constructs an openpyxl Workbook formatted 100% identically to the official IDFC FIRST Bank
    Bulk Disbursal Upload Template ('IDFC Sheet').
    
    Includes:
    - Row 1: Header (38.25 height, Soft Blue #B4C6E7 fill, 10pt regular Calibri, thin borders)
    - Row 2: Instructions (102.0 height, Pastel Blue #D9E1F2 fill, 10pt italic Calibri, wrapped)
    - Rows 3+: Data rows with exact column widths, '@' text format, and '0.00' amount format.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "IDFC Sheet"
    ws.views.sheetView[0].showGridLines = True

    # Column widths matching official template
    col_widths = {
        "A": 22.57,  # Beneficiary Name
        "B": 25.86,  # Beneficiary Account Number
        "C": 21.43,  # IFSC
        "D": 18.14,  # Transaction Type
        "E": 18.57,  # Debit Account Number
        "F": 15.86,  # Transaction Date (DD/MM/YYYY)
        "G": 13.14,  # Amount
        "H": 14.14,  # Currency
        "I": 28.00,  # Beneficiary Email ID
        "J": 23.43,  # Remarks
        "K": 13.00,  # Custom Header – 1
        "L": 13.00,  # Custom Header – 2
        "M": 13.00,  # Custom Header – 3
        "N": 13.00,  # Custom Header – 4
        "O": 13.00,  # Custom Header – 5
    }
    for col, width in col_widths.items():
        ws.column_dimensions[col].width = width

    ws.row_dimensions[1].height = 38.25
    ws.row_dimensions[2].height = 102.0

    headers_r1 = [
        "Beneficiary Name",
        "Beneficiary Account Number",
        "IFSC",
        "Transaction Type",
        "Debit Account Number",
        "Transaction Date",
        "Amount",
        "Currency",
        "Beneficiary Email ID",
        "Remarks",
        "Custom Header – 1",
        "Custom Header – 2",
        "Custom Header – 3",
        "Custom Header – 4",
        "Custom Header – 5",
    ]

    headers_r2 = [
        "Enter beneficiary name.\nMANDATORY",
        "Enter beneficiary account number. \nThis can be IDFC FIRST Bank account or other Bank account.\nMANDATORY",
        "Enter beneficiary bank IFSC code. Required only for Inter bank (NEFT/RTGS) payment.",
        "Enter payment type:\nIFT - Within Bank payment\nNEFT - Inter-Bank(NEFT) payment\nRTGS - Inter-Bank(RTGS) payment\nMANDATORY",
        "Enter debit account number. This should be IDFC FIRST Bank account only. User should have access to do transaction on this account",
        "Enter transaction value date. Should be today's date or future date.\nMANDATORY\nDD/MM/YYYY format",
        "Enter payment amount.\nMANDATORY",
        "Enter transaction currency. Should be INR only.\nMANDATORY",
        "Enter beneficiary email id\nOPTIONAL",
        "Enter remarks\nOPTIONAL",
        "Credit Advice:\nEnter Custom Info -1\nNote: Header label is editable in Row 1\nOPTIONAL",
        "Credit Advice:\nEnter Custom Info -2\nNote: Header label is editable in Row 1\nOPTIONAL",
        "Credit Advice:\nEnter Custom Info -3\nNote: Header label is editable in Row 1\nOPTIONAL",
        "Credit Advice:\nEnter Custom Info -4\nNote: Header label is editable in Row 1\nOPTIONAL",
        "Credit Advice:\nEnter Custom Info -5\nNote: Header label is editable in Row 1\nOPTIONAL",
    ]

    fill_r1 = PatternFill(fill_type="solid", start_color="B4C6E7", end_color="B4C6E7")
    fill_r2 = PatternFill(fill_type="solid", start_color="D9E1F2", end_color="D9E1F2")

    font_r1 = Font(name="Calibri", size=10, bold=False, italic=False, color="000000")
    font_r2 = Font(name="Calibri", size=10, bold=False, italic=True, color="000000")
    font_data = Font(name="Calibri", size=11, bold=False, italic=False, color="000000")

    thin_side = Side(border_style="thin", color="000000")
    thin_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    align_center_wrap = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # Render Header 1
    for c_idx, val in enumerate(headers_r1, 1):
        c = ws.cell(1, c_idx, val)
        c.fill = fill_r1
        c.font = font_r1
        c.border = thin_border
        c.alignment = align_center_wrap

    # Render Header 2
    for c_idx, val in enumerate(headers_r2, 1):
        c = ws.cell(2, c_idx, val)
        c.fill = fill_r2
        c.font = font_r2
        c.border = thin_border
        c.alignment = align_center_wrap

    # Default Transaction Date: today's date formatted as DD/MM/YYYY
    if not transaction_date_str:
        today_date = getdate(nowdate())
        transaction_date_str = today_date.strftime("%d/%m/%Y")

    curr_row = 3
    for item in payment_rows:
        raw_b_name = str(item.get("beneficiary_name") or "").strip().upper()
        # Clean special characters: replace & with AND, remove characters not allowed by IDFC CMS
        cleaned_b_name = raw_b_name.replace("&", "AND")
        cleaned_b_name = re.sub(r'[^A-Z0-9\s\.\-]', ' ', cleaned_b_name)
        beneficiary_name = re.sub(r'\s+', ' ', cleaned_b_name).strip() or "BENEFICIARY"

        account_no = re.sub(r'[^0-9A-Za-z]', '', str(item.get("beneficiary_account_number") or "").strip())
        ifsc = str(item.get("ifsc") or "").strip().upper()
        amount = flt(item.get("amount") or 0.0)

        # IDFC Banking Transaction Type Rules:
        # 1. IFT: Within IDFC First Bank transfer (IFSC starts with IDFB)
        # 2. RTGS: Inter-bank transfer where amount >= 200,000 (2 Lakhs)
        # 3. NEFT: Standard Inter-bank transfer
        user_tx_type = str(item.get("transaction_type") or "").strip().upper()
        if ifsc.startswith("IDFB"):
            tx_type = "IFT"
        elif user_tx_type in ("IFT", "RTGS", "NEFT"):
            tx_type = user_tx_type
        elif amount >= 200000.0:
            tx_type = "RTGS"
        else:
            tx_type = "NEFT"

        debit_acc = str(item.get("debit_account_number") or debit_account_no or "").strip()
        tx_date = str(item.get("transaction_date") or transaction_date_str).strip()
        currency = "INR"
        email = str(item.get("beneficiary_email") or "").strip() or None

        raw_remarks = str(item.get("remarks") or "").strip()
        cleaned_remarks = re.sub(r'[^A-Z0-9\s\.\-_/]', ' ', raw_remarks.upper())
        remarks = re.sub(r'\s+', ' ', cleaned_remarks).strip()[:30] if raw_remarks else None

        row_vals = [
            beneficiary_name,
            account_no,
            ifsc,
            tx_type,
            debit_acc,
            tx_date,
            amount,
            currency,
            email,
            remarks,
            None,  # Custom 1
            None,  # Custom 2
            None,  # Custom 3
            None,  # Custom 4
            None,  # Custom 5
        ]

        for c_idx, val in enumerate(row_vals, 1):
            cell = ws.cell(curr_row, c_idx)
            cell.font = font_data
            if val is not None:
                cell.value = val

            # Text format (@) for bank accounts, IFSC, dates, etc.
            if c_idx in (1, 2, 3, 4, 5, 6, 8, 9, 10, 11, 12, 13, 14, 15):
                cell.number_format = "@"
            elif c_idx == 7:
                cell.number_format = "0.00"

        curr_row += 1

    buf = io.BytesIO()
    wb.save(buf)
    file_bytes = buf.getvalue()
    filename = f"{filename_prefix}_{nowdate()}.xlsx"

    return filename, file_bytes


@frappe.whitelist()
def download_idfc_bank_batch_excel(batch_name: str):
    """
    Generates and downloads the official IDFC Bank Bulk Upload Excel (.xlsx)
    for all approved reimbursement vouchers inside a Weekly Accounts Audit Batch.
    """
    if not batch_name:
        frappe.throw(_("Batch name is required."))

    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)
    company = batch.company or frappe.defaults.get_user_default("Company")
    debit_account = get_company_debit_account(company)

    # Format batch transaction date (DD/MM/YYYY)
    b_date = getdate(batch.batch_date or nowdate())
    tx_date_str = b_date.strftime("%d/%m/%Y")

    items = [it for it in (batch.items or []) if it.voucher_no and it.status not in ("Disputed / Returned", "Returned to Employee", "Returned to Receptionist")]
    if not items:
        frappe.throw(_("No approved, non-disputed vouchers found in this batch."))

    # Aggregate by Employee to produce clean 1-row-per-employee bank disbursal entries
    emp_groups: Dict[str, Dict[str, Any]] = OrderedDict()

    for it in items:
        claim_name = it.voucher_no
        try:
            claim = frappe.get_doc("Employee Reimbursement Claim", claim_name)
        except Exception:
            continue

        emp_id = claim.employee or getattr(it, "employee_id", None) or getattr(it, "employee", None)
        if not emp_id:
            continue

        # Fetch latest employee bank records
        emp_info = frappe.db.get_value(
            "Employee",
            emp_id,
            ["employee_name", "bank_name", "bank_ac_no", "ifsc_code", "custom_ifsc_code", "company_email", "personal_email"],
            as_dict=True
        ) or {}

        # Prioritize claim bank account details, fallback to master
        b_name = (
            claim.get("bank_account_name")
            or claim.get("employee_name")
            or emp_info.get("employee_name")
            or emp_id
        )
        b_ac = (
            claim.get("bank_account_number")
            or emp_info.get("bank_ac_no")
            or ""
        )
        b_ifsc = (
            claim.get("bank_ifsc_code")
            or emp_info.get("custom_ifsc_code")
            or emp_info.get("ifsc_code")
            or ""
        )
        email = _resolve_employee_beneficiary_email(emp_id, claim)

        sanctioned_amt = flt(claim.get("net_payable_amount") or claim.get("sanctioned_amount") or claim.get("total_amount") or claim.get("total_claim_amount") or it.get("claimed_amount") or 0.0)

        if emp_id not in emp_groups:
            emp_groups[emp_id] = {
                "beneficiary_name": b_name,
                "beneficiary_account_number": str(b_ac).strip(),
                "ifsc": str(b_ifsc).strip().upper(),
                "debit_account_number": debit_account,
                "transaction_date": tx_date_str,
                "amount": sanctioned_amt,
                "currency": "INR",
                "beneficiary_email": email,
                "remarks": f"REIMBURSEMENT BATCH {batch.name}",
                "vouchers": [claim_name],
            }
        else:
            emp_groups[emp_id]["amount"] += sanctioned_amt
            emp_groups[emp_id]["vouchers"].append(claim_name)
            if not emp_groups[emp_id].get("beneficiary_email") and email:
                emp_groups[emp_id]["beneficiary_email"] = email

    payment_rows = list(emp_groups.values())
    if not payment_rows:
        frappe.throw(_("Could not extract valid employee payment records from this batch."))

    filename, filebytes = generate_idfc_bank_excel_bytes(
        payment_rows=payment_rows,
        debit_account_no=debit_account,
        transaction_date_str=tx_date_str,
        filename_prefix=f"IDFC_Bank_Bulk_Upload_{batch_name}"
    )

    frappe.response["filename"] = filename
    frappe.response["filecontent"] = filebytes
    frappe.response["type"] = "binary"


@frappe.whitelist()
def download_idfc_report_excel(filters: Any = None):
    """
    Direct Excel download endpoint for the IDFC Bank Disbursal Desk Report.
    """
    if isinstance(filters, str):
        try:
            filters = json.loads(filters)
        except Exception:
            filters = {}
    elif not filters:
        filters = {}

    from ap_automation.ap_automation.report.idfc_bank_disbursal_report.idfc_bank_disbursal_report import execute

    columns, data = execute(filters)

    company = filters.get("company") or frappe.defaults.get_user_default("Company")
    debit_account = get_company_debit_account(company)
    tx_date_str = getdate(nowdate()).strftime("%d/%m/%Y")

    payment_rows = []
    for row in data:
        payment_rows.append({
            "beneficiary_name": row.get("beneficiary_name"),
            "beneficiary_account_number": row.get("beneficiary_account_number"),
            "ifsc": row.get("ifsc"),
            "debit_account_number": row.get("debit_account_number") or debit_account,
            "transaction_date": row.get("transaction_date") or tx_date_str,
            "amount": flt(row.get("amount") or 0.0),
            "currency": "INR",
            "beneficiary_email": row.get("beneficiary_email"),
            "remarks": row.get("remarks") or "IDFC REIMBURSEMENT DISBURSAL",
        })

    if not payment_rows:
        frappe.throw(_("No payment records found for the selected filters."))

    filename, filebytes = generate_idfc_bank_excel_bytes(
        payment_rows=payment_rows,
        debit_account_no=debit_account,
        transaction_date_str=tx_date_str,
        filename_prefix=f"IDFC_Bank_Report_{company or 'All'}"
    )

    frappe.response["filename"] = filename
    frappe.response["filecontent"] = filebytes
    frappe.response["type"] = "binary"


@frappe.whitelist()
def download_idfc_petty_cash_excel(voucher_name: str):
    """
    Direct endpoint: Generates and downloads the official IDFC Bank Bulk Disbursal Excel (.xlsx)
    for a Petty Cash Entry after Director Approval.
    """
    if not voucher_name:
        frappe.throw(_("Petty cash voucher name is required."))

    doc = frappe.get_doc("Petty Cash Entry", voucher_name)
    company = doc.company or frappe.defaults.get_user_default("Company")
    debit_account = get_company_debit_account(company)

    # Format transaction date (DD/MM/YYYY)
    p_date = getdate(doc.posting_date or nowdate())
    tx_date_str = p_date.strftime("%d/%m/%Y")

    # Fetch employee email and bank details if missing
    emp_info = {}
    if doc.custodian:
        emp_info = frappe.db.get_value(
            "Employee",
            doc.custodian,
            ["employee_name", "company_email", "personal_email", "bank_ac_no", "ifsc_code", "custom_ifsc_code"],
            as_dict=True
        ) or {}

    b_name = (
        doc.get("beneficiary_name")
        or emp_info.get("employee_name")
        or doc.custodian
    )
    b_ac = (
        doc.get("custodian_bank_account")
        or emp_info.get("bank_ac_no")
        or ""
    )
    b_ifsc = (
        doc.get("custodian_ifsc_code")
        or emp_info.get("custom_ifsc_code")
        or emp_info.get("ifsc_code")
        or ""
    )
    if not str(b_ac).strip() or not str(b_ifsc).strip():
        frappe.throw(
            _("Custodian Bank Account Number or IFSC Code is missing for Custodian {0} ({1}). "
              "Please update bank details in Employee Master before downloading IDFC Disbursal Excel.")
            .format(doc.custodian, b_name)
        )
    email = emp_info.get("company_email") or emp_info.get("personal_email") or ""

    payment_row = {
        "beneficiary_name": str(b_name).strip().upper(),
        "beneficiary_account_number": str(b_ac).strip(),
        "ifsc": str(b_ifsc).strip().upper(),
        "transaction_type": "NEFT",
        "debit_account_number": debit_account,
        "transaction_date": tx_date_str,
        "amount": flt(doc.total_amount or 0.0),
        "currency": "INR",
        "beneficiary_email": email,
        "remarks": f"PETTY CASH {doc.name}",
    }

    filename, filebytes = generate_idfc_bank_excel_bytes(
        payment_rows=[payment_row],
        debit_account_no=debit_account,
        transaction_date_str=tx_date_str,
        filename_prefix=f"IDFC_Bank_Petty_Cash_{doc.name}"
    )

    frappe.response["filename"] = filename
    frappe.response["filecontent"] = filebytes
    frappe.response["type"] = "binary"


@frappe.whitelist()
def download_idfc_admin_weekly_excel(voucher_name: str):
    """
    Direct endpoint: Generates and downloads the official IDFC Bank Bulk Disbursal Excel (.xlsx)
    for Admin Weekly Vendor Claim after Accounts L2 / Director Approval.
    Contains only valid vendor line items.
    """
    if not voucher_name:
        frappe.throw(_("Voucher name is required."))

    doc = frappe.get_doc("Admin Weekly Vendor Claim", voucher_name)
    company = doc.company or frappe.defaults.get_user_default("Company")
    debit_account = get_company_debit_account(company)

    # Format transaction date (DD/MM/YYYY)
    p_date = getdate(doc.posting_date or nowdate())
    tx_date_str = p_date.strftime("%d/%m/%Y")

    payment_rows = []
    for idx, row in enumerate(doc.vendor_lines or [], start=1):
        if getattr(row, "line_status", "Pending") == "Disputed / Discrepancy":
            continue

        b_name = _resolve_vendor_beneficiary_name(
            getattr(row, "bank_beneficiary_name", None),
            getattr(row, "vendor_name", None),
            getattr(row, "vendor", None),
            fallback=f"Vendor {idx}",
        )
        b_ac = getattr(row, "bank_account_number", "") or ""
        b_ifsc = getattr(row, "bank_ifsc_code", "") or ""
        amount = flt(getattr(row, "amount", 0.0) or 0.0)

        # Skip non-payable rows
        if amount <= 0:
            continue

        if not str(b_ac).strip() or not str(b_ifsc).strip():
            frappe.throw(
                _("Row #{0} (Vendor: {1}) is missing Bank Account Number or IFSC Code. "
                  "Please ensure all payable vendor lines have banking details before downloading IDFC Excel.")
                .format(idx, b_name)
            )

        # Transaction Type resolution per IDFC Banking Rules:
        # 1. IFT: Within IDFC First Bank transfer (IFSC starts with IDFB)
        # 2. RTGS: Inter-bank transfer where amount >= 200,000 (2 Lakhs)
        # 3. NEFT: Standard Inter-bank transfer
        if b_ifsc.upper().startswith("IDFB"):
            tx_type = "IFT"
        elif amount >= 200000.0:
            tx_type = "RTGS"
        else:
            tx_type = "NEFT"

        supplier_email = _resolve_spoc_creator_email(doc, getattr(row, "vendor", None))

        inv_ref = getattr(row, "invoice_number", "") or f"L{idx}"
        remarks = f"ADMIN {doc.name} {inv_ref}".strip()[:30]

        payment_rows.append({
            "beneficiary_name": str(b_name).strip().upper(),
            "beneficiary_account_number": str(b_ac).strip(),
            "ifsc": str(b_ifsc).strip().upper(),
            "transaction_type": tx_type,
            "debit_account_number": debit_account,
            "transaction_date": tx_date_str,
            "amount": amount,
            "currency": "INR",
            "beneficiary_email": supplier_email,
            "remarks": remarks,
        })

    if not payment_rows:
        frappe.throw(_("No payable vendor line items found in this weekly claim to generate IDFC bank file."))

    filename, filebytes = generate_idfc_bank_excel_bytes(
        payment_rows=payment_rows,
        debit_account_no=debit_account,
        transaction_date_str=tx_date_str,
        filename_prefix=f"IDFC_Bank_Admin_Weekly_{doc.name}"
    )

    frappe.response["filename"] = filename
    frappe.response["filecontent"] = filebytes
    frappe.response["type"] = "binary"


@frappe.whitelist()
def download_idfc_employee_reimbursement_excel(voucher_name: str):
    """
    Direct endpoint: Generates and downloads the official IDFC Bank Bulk Disbursal Excel (.xlsx)
    for Employee Reimbursement Claim after Accounts L2 / Director Approval.
    Valid for all 5 reimbursement categories.
    """
    if not voucher_name:
        frappe.throw(_("Voucher name is required."))

    doc = frappe.get_doc("Employee Reimbursement Claim", voucher_name)
    company = doc.company or frappe.defaults.get_user_default("Company")
    debit_account = get_company_debit_account(company)

    # Format transaction date (DD/MM/YYYY)
    p_date = getdate(doc.posting_date or nowdate())
    tx_date_str = p_date.strftime("%d/%m/%Y")

    # Fetch employee bank details if not present on doc
    emp_info = {}
    if doc.employee:
        emp_info = frappe.db.get_value(
            "Employee",
            doc.employee,
            ["employee_name", "company_email", "personal_email", "bank_name", "bank_ac_no", "ifsc_code", "custom_ifsc_code"],
            as_dict=True
        ) or {}

    b_name = (
        doc.get("employee_name")
        or emp_info.get("employee_name")
        or doc.employee
    )
    b_ac = (
        doc.get("bank_account_number")
        or emp_info.get("bank_ac_no")
        or ""
    )
    from ap_automation.services.hrms_hierarchy_service import resolve_employee_ifsc

    b_ifsc = resolve_employee_ifsc(
        doc.get("bank_ifsc_code"),
        emp_info.get("custom_ifsc_code"),
        emp_info.get("ifsc_code"),
    )
    if not str(b_ac).strip() or not str(b_ifsc).strip():
        frappe.throw(
            _("Bank Account Number or IFSC Code is missing for Claimant {0} ({1}). "
              "Please update bank details before downloading IDFC Disbursal Excel.")
            .format(doc.employee, b_name)
        )
    email = emp_info.get("company_email") or emp_info.get("personal_email") or ""

    # Net payable amount (sanctioned_amount -> net_payable_amount -> total_amount)
    amount = flt(doc.get("net_payable_amount") or doc.get("sanctioned_amount") or doc.get("total_amount") or 0.0)
    if amount <= 0:
        frappe.throw(_("No payable amount found on this reimbursement claim."))

    # Transaction Type resolution per IDFC Banking Rules:
    # 1. IFT: Within IDFC First Bank transfer (IFSC starts with IDFB)
    # 2. RTGS: Inter-bank transfer where amount >= 200,000 (2 Lakhs)
    # 3. NEFT: Standard Inter-bank transfer
    clean_ifsc = str(b_ifsc).strip().upper()
    if clean_ifsc.startswith("IDFB"):
        tx_type = "IFT"
    elif amount >= 200000.0:
        tx_type = "RTGS"
    else:
        tx_type = "NEFT"

    payment_row = {
        "beneficiary_name": str(b_name).strip().upper(),
        "beneficiary_account_number": str(b_ac).strip(),
        "ifsc": clean_ifsc,
        "transaction_type": tx_type,
        "debit_account_number": debit_account,
        "transaction_date": tx_date_str,
        "amount": amount,
        "currency": "INR",
        "beneficiary_email": email,
        "remarks": f"REIMB {doc.name}"[:30],
    }

    filename, filebytes = generate_idfc_bank_excel_bytes(
        payment_rows=[payment_row],
        debit_account_no=debit_account,
        transaction_date_str=tx_date_str,
        filename_prefix=f"IDFC_Bank_Reimbursement_{doc.name}"
    )

    frappe.response["filename"] = filename
    frappe.response["filecontent"] = filebytes
    frappe.response["type"] = "binary"


IDFC_EXPORT_AUTHORIZED_ROLES = {
    "Accounts L1 Auditor",
    "Accounts User",
    "Accounts Manager",
    "Accounts Director",
    "Payment Releaser",
    "AP Director",
    "System Manager",
    "Administrator",
}


def _assert_idfc_export_role() -> None:
    """Restricts corporate IDFC bank upload Excel generation to authorized Finance/AP roles."""
    user = frappe.session.user if getattr(frappe, "session", None) else "Administrator"
    if user == "Administrator":
        return
    user_roles = set(frappe.get_roles(user))
    if not user_roles.intersection(IDFC_EXPORT_AUTHORIZED_ROLES):
        frappe.throw(
            _("Unauthorized: Only authorized Accounts or Payment Releaser users can download IDFC Bank Disbursal Excel templates."),
            exc=frappe.PermissionError
        )


@frappe.whitelist()
def download_idfc_vendor_invoice_excel(voucher_name: str):
    """
    Direct endpoint: Generates and downloads the official IDFC Bank Bulk Disbursal Excel (.xlsx)
    for Vendor Invoice Claim after Accounts L2 / Director Approval.
    """
    _assert_idfc_export_role()

    if not voucher_name:
        frappe.throw(_("Voucher name is required."))

    doc = frappe.get_doc("Vendor Invoice Claim", voucher_name)
    if doc.status not in ("Approved for Payment", "Queued in Batch", "Paid"):
        frappe.throw(
            _("Cannot generate IDFC Bank Excel for Vendor Invoice Claim {0}: current status is '{1}'. Must be 'Approved for Payment' first.")
            .format(doc.name, doc.status)
        )
    company = doc.company or frappe.defaults.get_user_default("Company")
    debit_account = get_company_debit_account(company)

    # Format transaction date (DD/MM/YYYY)
    p_date = getdate(doc.get("posting_date") or doc.get("invoice_date") or nowdate())
    tx_date_str = p_date.strftime("%d/%m/%Y")

    items = getattr(doc, "items", None) or []
    payment_rows = []

    if items:
        for idx, row in enumerate(items, start=1):
            if getattr(row, "line_status", "Pending") == "Disputed / Discrepancy":
                continue
            amt = flt(row.amount)
            if amt <= 0:
                continue

            b_name = _resolve_vendor_beneficiary_name(row.bank_beneficiary_name, row.vendor_name, row.vendor)
            b_ac = (row.bank_account_number or "").strip()
            b_ifsc = (row.bank_ifsc_code or "").strip().upper()
            if not b_ac or not b_ifsc:
                frappe.throw(
                    _("Row #{0} ({1}): Vendor Bank Account Number or IFSC Code is missing on Vendor Invoice Claim {2}. "
                      "Please provide verified banking details before generating IDFC Disbursal Excel.")
                    .format(idx, b_name, voucher_name)
                )

            clean_ifsc = b_ifsc
            if clean_ifsc.startswith("IDFB"):
                tx_type = "IFT"
            elif amt >= 200000.0:
                tx_type = "RTGS"
            else:
                tx_type = "NEFT"

            supplier_email = _resolve_spoc_creator_email(doc, getattr(row, "vendor", None))

            inv_ref = getattr(row, "invoice_number", "") or f"L{idx}"
            remarks = f"VINV {doc.name} {inv_ref}".strip()[:30]

            payment_rows.append({
                "beneficiary_name": str(b_name).strip().upper(),
                "beneficiary_account_number": str(b_ac).strip(),
                "ifsc": clean_ifsc,
                "transaction_type": tx_type,
                "debit_account_number": debit_account,
                "transaction_date": tx_date_str,
                "amount": amt,
                "currency": "INR",
                "beneficiary_email": supplier_email,
                "remarks": remarks,
            })
    else:
        b_name = _resolve_vendor_beneficiary_name(doc.get("bank_beneficiary_name"), doc.get("vendor_name"), doc.get("vendor"))
        b_ac = doc.get("bank_account_number") or ""
        b_ifsc = doc.get("bank_ifsc_code") or ""
        if not str(b_ac).strip() or not str(b_ifsc).strip():
            frappe.throw(
                _("Vendor Bank Account Number or IFSC Code is missing on Vendor Invoice Claim {0}. "
                  "Please provide verified banking details before generating IDFC Disbursal Excel.")
                .format(voucher_name)
            )

        amount = flt(doc.get("net_payable_amount") or doc.get("total_amount") or doc.get("total_invoice_amount") or 0.0)
        if amount <= 0:
            frappe.throw(_("No payable amount found on this vendor invoice claim."))

        email = ""
        if doc.get("vendor"):
            email = frappe.db.get_value("Supplier", doc.vendor, "email_id") or ""

        clean_ifsc = str(b_ifsc).strip().upper()
        if clean_ifsc.startswith("IDFB"):
            tx_type = "IFT"
        elif amount >= 200000.0:
            tx_type = "RTGS"
        else:
            tx_type = "NEFT"

        payment_rows.append({
            "beneficiary_name": str(b_name).strip().upper(),
            "beneficiary_account_number": str(b_ac).strip(),
            "ifsc": clean_ifsc,
            "transaction_type": tx_type,
            "debit_account_number": debit_account,
            "transaction_date": tx_date_str,
            "amount": amount,
            "currency": "INR",
            "beneficiary_email": email,
            "remarks": f"VINV {doc.name}"[:30],
        })

    if not payment_rows:
        frappe.throw(_("No payable vendor items found on Vendor Invoice Claim {0}.").format(doc.name))

    filename, filebytes = generate_idfc_bank_excel_bytes(
        payment_rows=payment_rows,
        debit_account_no=debit_account,
        transaction_date_str=tx_date_str,
        filename_prefix=f"IDFC_Bank_Vendor_{doc.name}"
    )

    frappe.response["filename"] = filename
    frappe.response["filecontent"] = filebytes
    frappe.response["type"] = "binary"



@frappe.whitelist()
def download_idfc_weekly_vendor_batch_excel(batch_name: str):
    """
    Generates and downloads the official IDFC Bank Bulk Disbursal Excel (.xlsx)
    for all approved commercial vendor invoices in a Weekly Vendor Payment Batch.
    """
    if not batch_name:
        frappe.throw(_("Batch name is required."))

    batch = frappe.get_doc("Weekly Vendor Payment Batch", batch_name)
    company = batch.company or frappe.defaults.get_user_default("Company")
    debit_account = get_company_debit_account(company)

    b_date = getdate(batch.batch_date or nowdate())
    tx_date_str = b_date.strftime("%d/%m/%Y")

    items = [it for it in (batch.items or []) if it.status != "Disputed / Excluded"]
    if not items:
        frappe.throw(_("No approved, non-disputed vendor invoices found in this batch."))

    # Aggregate by Supplier / Vendor to consolidate multiple invoices for the same vendor into 1 clean payout row
    vendor_groups: Dict[str, Dict[str, Any]] = OrderedDict()

    for it in items:
        supplier_id = it.supplier
        payable_amt = flt(it.net_payable_amount)
        if payable_amt <= 0:
            continue

        claim_doc = frappe.get_doc("Vendor Invoice Claim", it.invoice_claim) if it.invoice_claim and frappe.db.exists("Vendor Invoice Claim", it.invoice_claim) else None
        b_name = _resolve_vendor_beneficiary_name(
            bank_beneficiary_name=it.supplier_name,
            vendor_name=it.supplier_name,
            vendor_id=supplier_id,
        )
        b_ac = it.bank_account_number or ""
        b_ifsc = it.bank_ifsc or ""

        # Pre-export safety validation
        if not str(b_ac).strip() or not str(b_ifsc).strip():
            frappe.throw(
                _("Vendor '{0}' ({1}) in invoice claim '{2}' is missing Bank Account Number or IFSC Code. "
                  "Please ensure all vendors in the batch have verified banking details before exporting.")
                .format(b_name, supplier_id, it.invoice_claim)
            )

        email = _resolve_spoc_creator_email(doc=claim_doc, supplier_id=supplier_id)

        if supplier_id not in vendor_groups:
            vendor_groups[supplier_id] = {
                "beneficiary_name": b_name,
                "beneficiary_account_number": str(b_ac).strip(),
                "ifsc": str(b_ifsc).strip().upper(),
                "debit_account_number": debit_account,
                "transaction_date": tx_date_str,
                "amount": payable_amt,
                "currency": "INR",
                "beneficiary_email": email,
                "remarks": f"VENDOR BATCH {batch.name}",
                "vouchers": [it.invoice_claim],
            }
        else:
            vendor_groups[supplier_id]["amount"] += payable_amt
            vendor_groups[supplier_id]["vouchers"].append(it.invoice_claim)

    payment_rows = list(vendor_groups.values())
    if not payment_rows:
        frappe.throw(_("Could not extract valid vendor payment records from this batch."))

    filename, filebytes = generate_idfc_bank_excel_bytes(
        payment_rows=payment_rows,
        debit_account_no=debit_account,
        transaction_date_str=tx_date_str,
        filename_prefix=f"IDFC_Vendor_Batch_{batch_name}"
    )

    # Archive latest IDFC Bank Disbursal Excel onto the Weekly Vendor Payment Batch for audit trail
    try:
        from frappe.utils.file_manager import save_file
        save_file(filename, filebytes, "Weekly Vendor Payment Batch", batch.name, is_private=1)
    except Exception:
        pass

    frappe.response["filename"] = filename
    frappe.response["filecontent"] = filebytes
    frappe.response["type"] = "download"


def _resolve_spoc_beneficiary_name(doc) -> str:
    """Resolves human-readable employee/user name instead of email ID for bank beneficiary fields."""
    spoc_emp_name = frappe.db.get_value("Employee", {"user_id": doc.spoc}, "employee_name") if getattr(doc, "spoc", None) else None
    spoc_user_fullname = frappe.db.get_value("User", doc.spoc, "full_name") if getattr(doc, "spoc", None) else None
    return (
        (doc.spoc_name if getattr(doc, "spoc_name", None) and "@" not in doc.spoc_name else None)
        or spoc_emp_name
        or spoc_user_fullname
        or getattr(doc, "spoc", None)
        or "Event SPOC"
    )


@frappe.whitelist()
def download_idfc_event_advance_excel(advance_name: str):
    """
    Generates and downloads the official IDFC Bank Bulk Disbursal Excel (.xlsx)
    for an Event Advance Request (Lane 4).
    Consolidates:
      1. Direct Vendor Payments (to verified vendor bank accounts)
      2. On-Ground Cash Imprest (to Event SPOC salary bank account)
    """
    _assert_idfc_export_role()

    if not advance_name:
        frappe.throw(_("Event Advance Request name is required."))

    doc = frappe.get_doc("Event Advance Request", advance_name)
    if doc.status not in ("Approved for Payment", "Queued in Batch", "Disbursed", "Disbursed via IDFC", "Paid"):
        frappe.throw(
            _("Cannot generate IDFC Bank Excel for Event Advance Request {0}: current status is '{1}'. Must complete Accounts Director Sign-Off ('Approved for Payment') first.")
            .format(doc.name, doc.status)
        )
    company = doc.company or frappe.defaults.get_user_default("Company")
    debit_account = get_company_debit_account(company)

    today_dt = getdate(nowdate())
    tx_date_str = today_dt.strftime("%d/%m/%Y")

    payment_rows: List[Dict[str, Any]] = []

    # 1. Direct Vendor Payments from itemized table
    for idx, row in enumerate(doc.imprest_items or [], start=1):
        mode = getattr(row, "payment_mode", "Cash / Petty Imprest")
        amt = flt(row.amount)
        if amt <= 0:
            continue

        if mode == "Direct Vendor Payment":
            b_name = (row.beneficiary_name or "Vendor").strip()
            b_ac = str(row.bank_account_number or "").strip()
            b_ifsc = str(row.bank_ifsc_code or "").strip().upper()

            if not b_ac or not b_ifsc:
                frappe.throw(
                    _("Direct Vendor Row #{0} ('{1}') is missing Bank Account Number or IFSC Code. "
                      "Both are strictly required for IDFC bulk disbursal.")
                    .format(idx, b_name)
                )

            rem = f"EVT-ADV {doc.name} {row.particulars or 'VEND'}"[:30]
            payment_rows.append({
                "beneficiary_name": b_name,
                "beneficiary_account_number": b_ac,
                "ifsc": b_ifsc,
                "debit_account_number": debit_account,
                "transaction_date": tx_date_str,
                "amount": amt,
                "currency": "INR",
                "beneficiary_email": "",
                "remarks": rem,
                "vouchers": [f"{doc.name}-ROW-{idx}"],
            })

    # 2. Cash / Petty Imprest payout to SPOC
    cash_total = flt(doc.total_cash_imprest_amount)
    if cash_total > 0:
        from ap_automation.services.event_budget_service import fetch_spoc_salary_bank
        from ap_automation.services.hrms_hierarchy_service import resolve_employee_ifsc

        spoc_name = _resolve_spoc_beneficiary_name(doc)
        live_bank = fetch_spoc_salary_bank(doc.spoc) if getattr(doc, "spoc", None) else {}
        spoc_ac = str(doc.bank_account_number or live_bank.get("bank_account_no") or "").strip()
        spoc_ifsc = resolve_employee_ifsc(doc.bank_ifsc_code, live_bank.get("ifsc_code"))

        if not spoc_ac or not spoc_ifsc:
            frappe.throw(
                _("Event SPOC '{0}' is missing Salary Bank Account Number or IFSC Code on the advance request. "
                  "Please ensure SPOC banking details are populated before downloading IDFC Disbursal file.")
                .format(spoc_name)
            )

        spoc_email = frappe.db.get_value("User", doc.spoc, "email") or ""
        rem = f"EVT-ADV {doc.name} CASH IMPREST"[:30]
        payment_rows.append({
            "beneficiary_name": spoc_name,
            "beneficiary_account_number": spoc_ac,
            "ifsc": spoc_ifsc,
            "debit_account_number": debit_account,
            "transaction_date": tx_date_str,
            "amount": cash_total,
            "currency": "INR",
            "beneficiary_email": spoc_email,
            "remarks": rem,
            "vouchers": [f"{doc.name}-CASH"],
        })

    if not payment_rows:
        frappe.throw(_("No valid payment rows found in Event Advance Request '{0}'.").format(doc.name))

    filename, filebytes = generate_idfc_bank_excel_bytes(
        payment_rows=payment_rows,
        debit_account_no=debit_account,
        transaction_date_str=tx_date_str,
        filename_prefix=f"IDFC_Event_Advance_{advance_name}"
    )

    frappe.response["filename"] = filename
    frappe.response["filecontent"] = filebytes
    frappe.response["type"] = "download"


def _stream_spoc_settlement_idfc_excel(doc, amount: float, prefix_tag: str, filename_prefix: str):
    """Shared IDFC Netbanking Excel builder for PAYABLE_TO_SPOC Event reimbursements."""
    if getattr(doc, "settlement_type", None) != "PAYABLE_TO_SPOC":
        frappe.throw(_("IDFC Disbursal Excel is only applicable for 'PAYABLE_TO_SPOC' settlements."))
    if doc.status not in ("Approved for Payment", "Settled"):
        frappe.throw(
            _("Cannot generate IDFC Bank Excel for {0} {1}: current status is '{2}'. Must be 'Approved for Payment' first.")
            .format(doc.doctype, doc.name, doc.status)
        )

    payable = flt(amount)
    if payable <= 0:
        frappe.throw(_("Net payable amount to SPOC must be greater than zero."))

    from ap_automation.services.event_budget_service import fetch_spoc_salary_bank
    bank_info = fetch_spoc_salary_bank(doc.spoc) if getattr(doc, "spoc", None) else {}
    spoc_ac = str((bank_info or {}).get("bank_account_no") or "").strip()
    spoc_ifsc = str((bank_info or {}).get("ifsc_code") or "").strip().upper()
    if not spoc_ac or not spoc_ifsc:
        frappe.throw(_("Event SPOC '{0}' is missing HRMS Salary Bank Account Number or IFSC Code.").format(doc.spoc))

    spoc_name = _resolve_spoc_beneficiary_name(doc)
    spoc_email = frappe.db.get_value("User", doc.spoc, "email") or "" if doc.spoc else ""

    company = doc.company or frappe.defaults.get_user_default("Company")
    debit_account = get_company_debit_account(company)
    tx_date_str = getdate(nowdate()).strftime("%d/%m/%Y")

    payment_rows = [{
        "beneficiary_name": spoc_name,
        "beneficiary_account_number": spoc_ac,
        "ifsc": spoc_ifsc,
        "debit_account_number": debit_account,
        "transaction_date": tx_date_str,
        "amount": payable,
        "currency": "INR",
        "beneficiary_email": spoc_email,
        "remarks": f"{prefix_tag} {doc.name}"[:30],
        "vouchers": [doc.name],
    }]

    filename, filebytes = generate_idfc_bank_excel_bytes(
        payment_rows=payment_rows,
        debit_account_no=debit_account,
        transaction_date_str=tx_date_str,
        filename_prefix=filename_prefix,
    )

    frappe.response["filename"] = filename
    frappe.response["filecontent"] = filebytes
    frappe.response["type"] = "download"


@frappe.whitelist()
def download_idfc_event_settlement_excel(settlement_name: str):
    """
    Generates and downloads the official IDFC Bank Disbursal Excel (.xlsx)
    for PAYABLE_TO_SPOC Event Settlement reimbursements after Accounts Director Sign-Off.
    """
    _assert_idfc_export_role()

    if not settlement_name:
        frappe.throw(_("Event Settlement name is required."))

    doc = frappe.get_doc("Event Settlement", settlement_name)
    _stream_spoc_settlement_idfc_excel(
        doc,
        amount=flt(doc.net_payable_to_spoc),
        prefix_tag="EVT-SET",
        filename_prefix=f"IDFC_Event_Settlement_{doc.name}",
    )


@frappe.whitelist()
def download_idfc_event_expense_claim_excel(claim_name: str):
    """
    Generates and downloads the official IDFC Bank Disbursal Excel (.xlsx)
    for unified Event Expense & Settlement Claims (PAYABLE_TO_SPOC) after Accounts Director Sign-Off.
    """
    _assert_idfc_export_role()

    if not claim_name:
        frappe.throw(_("Event Expense Claim name is required."))

    doc = frappe.get_doc("Event Expense Claim", claim_name)
    _stream_spoc_settlement_idfc_excel(
        doc,
        amount=flt(doc.net_payable_to_spoc),
        prefix_tag="EVT-CLM",
        filename_prefix=f"IDFC_Event_Claim_Settlement_{doc.name}",
    )
