# Copyright (c) 2026, Quanti and contributors
# For license information, please see license.txt

"""
Universal Expense Claim Receipt & Proof Aggregator Service
Collects, sanitizes, and packages all receipt attachments, tax invoices,
pre-approval screenshots, and audit trail documents across all spend lanes.
Provides permission-safe streaming of both Public and Private files directly
to the AP Proof & Receipt Gallery.
"""

import json
import os
import io
import mimetypes
import urllib.parse
import zipfile
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote

import frappe
from frappe import _
from ap_automation.exceptions import APValidationError, APSecurityError


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}

BATCH_AUDIT_ROLES = {
    "Accounts L1 Auditor",
    "Accounts Director",
    "AP Director",
    "Accounts Manager",
    "Admin L1 Approver",
    "Admin L2 Approver",
    "Admin Manager",
    "Receptionist",
    "Payment Releaser",
    "System Manager",
}


def _check_document_permission(doctype: str, docname: str, ptype: str = "read") -> None:
    """Verifies user has permission on the parent AP document or an enclosing audit batch."""
    if not doctype or not docname:
        return
    if frappe.has_permission(doctype, ptype=ptype, doc=docname):
        return

    user = frappe.session.user
    user_roles = set(frappe.get_roles(user)) if user else set()
    if ptype == "read" and (user == "Administrator" or user_roles.intersection(BATCH_AUDIT_ROLES)):
        if frappe.db.exists("Weekly Accounts Audit Item", {"voucher_no": docname}):
            return

    raise APSecurityError(
        f"Access Denied: You do not possess '{ptype}' permission on {doctype} #{docname}."
    )


def _unpack_raw_file_url(file_url: str) -> str:
    """Unpacks nested view_receipt_file?file_url=... query URLs cleanly."""
    clean = unquote((file_url or "").strip())
    if "file_url=" in clean:
        parsed = urllib.parse.parse_qs(urllib.parse.urlparse(clean).query)
        if parsed.get("file_url"):
            clean = unquote(parsed["file_url"][0].strip())
    return clean.split("?")[0]


def _resolve_physical_file_path(raw_url: str) -> Optional[str]:
    """Resolves public or private Frappe File path safely within the current site directory."""
    if not raw_url:
        return None

    clean_url = _unpack_raw_file_url(raw_url)
    site_path = os.path.normpath(frappe.get_site_path())
    file_name = os.path.basename(clean_url)
    rel_clean = clean_url.lstrip("/")

    candidates = []
    if clean_url.startswith("/private/files/"):
        candidates.append(os.path.join(site_path, rel_clean))
    elif clean_url.startswith("/files/"):
        candidates.append(os.path.join(site_path, "public", rel_clean))
    else:
        candidates.append(os.path.join(site_path, rel_clean))

    candidates.extend([
        os.path.join(site_path, "public", "files", file_name),
        os.path.join(site_path, "private", "files", file_name),
    ])

    for cand in candidates:
        norm = os.path.normpath(cand)
        if norm.startswith(site_path) and os.path.exists(norm) and os.path.isfile(norm):
            return norm

    # Fallback lookup via tabFile for moved or subfolder-stored files
    file_doc = (
        frappe.db.get_value("File", {"file_url": clean_url}, ["file_url", "is_private"], as_dict=True)
        or frappe.db.get_value("File", {"file_url": ["like", f"%{file_name}"]}, ["file_url", "is_private"], as_dict=True)
    )
    if file_doc and file_doc.get("file_url"):
        stored_url = file_doc["file_url"].lstrip("/")
        sub_path = (
            os.path.join(site_path, stored_url)
            if stored_url.startswith("private/")
            else os.path.join(site_path, "public", stored_url)
        )
        folder = "private/files" if file_doc.get("is_private") else "public/files"
        base_path = os.path.join(site_path, folder, os.path.basename(stored_url))
        for p in (sub_path, base_path):
            norm = os.path.normpath(p)
            if norm.startswith(site_path) and os.path.exists(norm) and os.path.isfile(norm):
                return norm

    return None


def _build_attachment_entry(
    *,
    doctype: str,
    docname: str,
    doc: Any,
    source: str,
    proof_type: str,
    proof_label: str,
    row_idx: Optional[int],
    merchant: str,
    vendor: str,
    category: str,
    expense_head: str,
    custom_ledger_name: str,
    description: str,
    amount: float,
    date_val: str,
    bill_no: str,
    file_url: str,
    taxable_value: float = 0.0,
    tds_rate: float = 0.0,
    tds_amount: float = 0.0,
    gst_rate: str = "",
    gst_amount: float = 0.0,
    company_voucher_no: str = "",
    company_voucher_date: str = "",
) -> Dict[str, Any]:
    """Builds a normalized attachment dictionary matching APReceiptGallery expectations."""
    clean_url = file_url.strip()
    file_name = clean_url.split("/")[-1].split("?")[0]
    ext = os.path.splitext(file_name)[1].lower()
    view_url = (
        f"/api/method/ap_automation.services.attachment_service.view_receipt_file"
        f"?file_url={quote(clean_url)}&doctype={quote(doctype)}&docname={quote(docname)}"
    )
    return {
        "source": source,
        "claim_doctype": doctype,
        "claim_name": docname,
        "proof_type": proof_type,
        "proof_label": proof_label,
        "row_idx": row_idx,
        "merchant": merchant or "Expense Item",
        "vendor": vendor or "",
        "vendor_name": vendor or "",
        "expense_head": expense_head or "",
        "custom_ledger_name": custom_ledger_name or "",
        "category": category or "Expense Line",
        "description": description or "",
        "amount": float(amount or 0.0),
        "date": str(date_val or ""),
        "bill_no": str(bill_no or ""),
        "jv_number": getattr(doc, "jv_number", None) or "",
        "jv_date": str(getattr(doc, "jv_date", "") or ""),
        "file_url": clean_url,
        "view_url": view_url,
        "file_name": file_name,
        "taxable_value": float(taxable_value or 0.0),
        "tds_rate": float(tds_rate or 0.0),
        "tds_amount": float(tds_amount or 0.0),
        "gst_rate": str(gst_rate or ""),
        "gst_amount": float(gst_amount or 0.0),
        "company_voucher_no": str(company_voucher_no or ""),
        "company_voucher_date": str(company_voucher_date or ""),
        "is_image": ext in IMAGE_EXTENSIONS,
        "is_pdf": ext == ".pdf",
        "extension": ext,
    }


def get_all_claim_attachments(doctype: str, docname: str) -> List[Dict[str, Any]]:
    """
    Scans child rows, legs, and parent fields of any AP Document
    to produce a consolidated, verified list of all digital receipts.
    Provides streaming view_url that bypasses 403 Forbidden errors on private files.
    """
    _check_document_permission(doctype, docname, ptype="read")

    doc = frappe.get_doc(doctype, docname)
    attachments: List[Dict[str, Any]] = []

    # 1. Scan Main Expense Lines (Petty Cash & Employee Reimbursements)
    if hasattr(doc, "expense_lines") and doc.expense_lines:
        for row in doc.expense_lines:
            r_idx = getattr(row, "idx", len(attachments) + 1)
            m_title = (
                getattr(row, "merchant_name", None)
                or getattr(row, "merchant", None)
                or getattr(row, "supplier_name", None)
                or getattr(row, "supplier", None)
                or "Expense Item"
            )
            r_vendor = getattr(row, "vendor_name", None) or getattr(row, "vendor", None) or m_title
            r_head = getattr(row, "expense_head", None) or getattr(row, "head_of_expense", None) or ""
            r_custom_head = getattr(row, "custom_ledger_name", None) or ""
            r_cat = (
                getattr(row, "expense_type", None)
                or getattr(row, "expense_category", None)
                or getattr(row, "vendor_category", None)
                or getattr(row, "category", None)
                or "Expense Line"
            )
            r_desc = (
                getattr(row, "description", None)
                or getattr(row, "remarks", None)
                or getattr(row, "particulars", None)
                or ""
            )
            r_amt = float(getattr(row, "amount", 0.0) or 0.0)
            r_date = str(getattr(row, "expense_date", "") or doc.get("posting_date", ""))
            r_bill = (
                getattr(row, "invoice_number", None)
                or getattr(row, "bill_number", None)
                or getattr(row, "bill_no", None)
                or getattr(row, "bill_ref", "")
            )

            proof_slots = [
                (
                    getattr(row, "receipt_attachment", None)
                    or getattr(row, "attach_receipt", None)
                    or getattr(row, "attachment", None),
                    "bill",
                    "🧾 1. Tax Invoice / Bill",
                    m_title,
                    r_cat,
                ),
                (
                    getattr(row, "payment_proof_attachment", None),
                    "payment",
                    "💳 2. Payment Proof (GPay/UPI)",
                    f"Payment Proof (GPay/UPI) — {m_title}",
                    "Payment Confirmation (GPay/UPI)",
                ),
                (
                    getattr(row, "additional_proof_attachment", None),
                    "extra",
                    "📎 3. Additional Proof",
                    f"Supporting Proof — {m_title}",
                    "Additional Supporting Proof",
                ),
            ]
            for f_url, p_type, p_label, p_merch, p_cat in proof_slots:
                if f_url and isinstance(f_url, str) and f_url.strip():
                    attachments.append(_build_attachment_entry(
                        doctype=doctype, docname=docname, doc=doc, source="row",
                        proof_type=p_type, proof_label=p_label, row_idx=r_idx,
                        merchant=p_merch, vendor=r_vendor, category=p_cat,
                        expense_head=r_head, custom_ledger_name=r_custom_head,
                        description=r_desc, amount=r_amt, date_val=r_date,
                        bill_no=r_bill, file_url=f_url,
                    ))

    # 2. Scan Multi-Leg Client Travel Table (legs or client_visit_legs)
    legs_rows = getattr(doc, "client_visit_legs", None) or getattr(doc, "legs", None) or []
    for leg in legs_rows:
        l_idx = getattr(leg, "idx", len(attachments) + 1)
        client_label = getattr(leg, "client_name", None) or "Client Visit"
        travel_mode = getattr(leg, "mode_of_travel", None) or "Travel"
        travel_desc = f"{client_label} ({travel_mode})"
        route_cat = f"Travel: {getattr(leg, 'from_location', '')} → {getattr(leg, 'to_location', '')}"
        l_amt = float(getattr(leg, "leg_amount", 0.0) or 0.0) + float(getattr(leg, "toll_parking_amount", 0.0) or 0.0)
        l_date = str(getattr(leg, "visit_date", "") or getattr(leg, "travel_date", "") or doc.get("posting_date", ""))
        l_desc = getattr(leg, "purpose", None) or getattr(leg, "purpose_of_visit", None) or getattr(leg, "description", None) or ""
        l_head = getattr(leg, "expense_head", None) or "TRAVEL EXPENSES"

        leg_slots = [
            (
                getattr(leg, "receipt_attachment", None)
                or getattr(leg, "toll_parking_receipt", None)
                or getattr(leg, "odometer_proof", None),
                "bill",
                "🧾 1. Travel Ticket / Bill",
                travel_desc,
                route_cat,
            ),
            (
                getattr(leg, "payment_proof_attachment", None),
                "payment",
                "💳 2. Payment Proof (GPay/UPI)",
                f"Payment Proof (GPay/UPI) — {travel_desc}",
                "Payment Confirmation (GPay/UPI)",
            ),
            (
                getattr(leg, "additional_proof_attachment", None),
                "extra",
                "📎 3. Additional Travel Proof",
                f"Additional Travel Proof — {travel_desc}",
                "Additional Supporting Proof",
            ),
        ]
        for f_url, p_type, p_label, p_merch, p_cat in leg_slots:
            if f_url and isinstance(f_url, str) and f_url.strip():
                attachments.append(_build_attachment_entry(
                    doctype=doctype, docname=docname, doc=doc, source="row",
                    proof_type=p_type, proof_label=p_label, row_idx=l_idx,
                    merchant=p_merch, vendor=client_label, category=p_cat,
                    expense_head=l_head, custom_ledger_name="",
                    description=l_desc, amount=l_amt, date_val=l_date,
                    bill_no=str(l_idx), file_url=f_url,
                ))

    # 3. Scan Generic other child tables
    other_child_tables = ["lines", "items", "instructions", "vendor_lines", "expense_items", "imprest_items", "quotations"]
    for table_field in other_child_tables:
        rows = getattr(doc, table_field, []) or []
        for row in rows:
            r_idx = getattr(row, "idx", len(attachments) + 1)
            raw_v = (
                getattr(row, "vendor_name", None)
                or getattr(row, "beneficiary_name", None)
                or getattr(row, "vendor", None)
                or getattr(row, "merchant_name", None)
                or getattr(row, "merchant", None)
                or getattr(row, "particulars", "")
            )
            r_head = getattr(row, "expense_head", None) or ""
            r_cat = getattr(row, "category", "") or getattr(row, "vendor_category", "") or getattr(row, "expense_type", "Expense Line")
            r_desc = getattr(row, "description", None) or getattr(row, "remarks", None) or getattr(row, "particulars", "")
            r_amt = float(getattr(row, "amount", 0.0) or getattr(row, "total_invoice_amount", 0.0) or getattr(row, "base_amount", 0.0) or 0.0)
            r_date = str(getattr(row, "invoice_date", "") or getattr(row, "expense_date", "") or getattr(row, "bill_date", "") or doc.get("posting_date", ""))
            r_bill = getattr(row, "invoice_number", "") or getattr(row, "bill_number", "")

            generic_slots = [
                (
                    getattr(row, "receipt_attachment", None)
                    or getattr(row, "attach_receipt", None)
                    or getattr(row, "attachment", None)
                    or getattr(row, "quote_attachment", None)
                    or getattr(row, "quotation_file", None)
                    or getattr(row, "tax_invoice_attachment", None),
                    "bill",
                    "🧾 1. Tax Invoice / Bill",
                    raw_v or getattr(row, "particulars", "Expense Item"),
                    r_cat,
                ),
                (
                    getattr(row, "payment_proof_attachment", None),
                    "payment",
                    "💳 2. Payment Proof (GPay/UPI)",
                    f"Payment Proof — {raw_v or 'Vendor'}",
                    "Payment Confirmation (GPay/UPI)",
                ),
                (
                    getattr(row, "po_attachment", None),
                    "extra",
                    "📄 PO / Approval Copy",
                    f"PO / Approval — {raw_v or 'Vendor'}",
                    "Purchase Order / Approval Proof",
                ),
                (
                    getattr(row, "additional_proof_attachment", None),
                    "extra",
                    "📎 3. Additional Proof",
                    f"Supporting Proof — {raw_v or 'Vendor'}",
                    "Additional Supporting Proof",
                ),
                (
                    getattr(row, "bank_proof_attachment", None),
                    "bank",
                    "🏦 Bank Cheque Proof",
                    f"Bank Cheque Proof — {raw_v or 'Vendor'}",
                    "Bank Account Proof (Cancelled Cheque)",
                ),
            ]
            r_taxable = float(getattr(row, "base_amount", 0.0) or 0.0)
            r_tds_rate = float(getattr(row, "tds_rate", 0.0) or 0.0)
            r_tds_amt = float(getattr(row, "tds_amount", 0.0) or 0.0)
            r_gst_rate = str(getattr(row, "gst_rate", "") or "")
            r_gst_amt = float(getattr(row, "gst_amount", 0.0) or 0.0)
            r_cv_no = str(getattr(row, "company_voucher_no", "") or "")
            r_cv_dt = str(getattr(row, "company_voucher_date", "") or "")
            for f_url, p_type, p_label, p_merch, p_cat in generic_slots:
                if f_url and isinstance(f_url, str) and f_url.strip():
                    attachments.append(_build_attachment_entry(
                        doctype=doctype, docname=docname, doc=doc, source="row",
                        proof_type=p_type, proof_label=p_label, row_idx=r_idx,
                        merchant=p_merch, vendor=raw_v, category=p_cat,
                        expense_head=r_head, custom_ledger_name="",
                        description=r_desc, amount=r_amt, date_val=r_date,
                        bill_no=r_bill, file_url=f_url,
                        taxable_value=r_taxable, tds_rate=r_tds_rate, tds_amount=r_tds_amt,
                        gst_rate=r_gst_rate, gst_amount=r_gst_amt,
                        company_voucher_no=r_cv_no, company_voucher_date=r_cv_dt,
                    ))

    # 4. Scan Parent-Level Direct Attachment Fields
    parent_vendor = getattr(doc, "vendor_name", None) or getattr(doc, "supplier_name", None) or getattr(doc, "vendor", None) or getattr(doc, "supplier", "")
    parent_fields = [
        ("activity_photo", "📸 Team Activity Photo Proof", "Team Engagement & Recreation", "bill"),
        ("pre_approval_attachment", "📋 Pre-Approval Authorization Screenshot", "Audit Proof Document", "extra"),
        ("tax_invoice_attachment", f"Vendor Tax Invoice — {parent_vendor}" if parent_vendor else "Vendor Tax Invoice", "Audit Proof Document", "bill"),
        ("email_approval_attachment", "Manager Email Approval", "Audit Proof Document", "payment"),
        ("bank_proof_attachment", f"Bank Cheque Proof — {parent_vendor}" if parent_vendor else "Bank Account Proof (Cancelled Cheque / Passbook)", "Bank Details Verification", "bank"),
        ("grn_attachment", "Goods Receipt Note / Delivery Proof", "Audit Proof Document", "extra"),
        ("advance_receipt_attachment", "Advance Payment Proof", "Audit Proof Document", "payment"),
        ("settlement_statement", "Event Settlement Statement", "Audit Proof Document", "extra"),
    ]

    p_amt = float(getattr(doc, "total_claim_amount", 0.0) or getattr(doc, "total_amount", 0.0) or getattr(doc, "total_invoice_amount", 0.0) or getattr(doc, "grand_total", 0.0) or 0.0)
    p_date = str(doc.get("posting_date", "") or doc.get("activity_date", "") or doc.get("invoice_date", ""))

    seen_row_urls = {
        (a.get("file_url") or "").strip().lower()
        for a in attachments
        if a.get("file_url")
    }
    for fieldname, label, cat_label, p_type in parent_fields:
        file_url = getattr(doc, fieldname, None)
        if file_url and isinstance(file_url, str) and file_url.strip():
            if file_url.strip().lower() in seen_row_urls:
                continue
            seen_row_urls.add(file_url.strip().lower())
            attachments.append(_build_attachment_entry(
                doctype=doctype, docname=docname, doc=doc, source="parent",
                proof_type=p_type, proof_label=label, row_idx=None,
                merchant=label, vendor=parent_vendor, category=cat_label,
                expense_head="", custom_ledger_name="",
                description="", amount=p_amt, date_val=p_date,
                bill_no=str(doc.get("name", "")), file_url=file_url,
            ))

    # 5. Include Daily Food Per Diem Breakdown Card for Employee Reimbursement Claim
    if doctype == "Employee Reimbursement Claim" and int(getattr(doc, "is_per_diem_claimed", 0) or 0) == 1:
        pd_amt = float(getattr(doc, "per_diem_amount", 0.0) or 0.0)
        if pd_amt > 0:
            pd_days = int(getattr(doc, "per_diem_days", 1) or 1)
            pd_note = str(getattr(doc, "per_diem_meals_note", "") or "").strip()
            pd_rows = getattr(doc, "per_diem_breakdown", []) or []
            rows_html = ""
            if pd_rows:
                for idx_r, r in enumerate(pd_rows, start=1):
                    b_ok = "✅ ₹100" if int(getattr(r, "claim_breakfast", 0) or 0) else "—"
                    l_ok = "✅ ₹200" if int(getattr(r, "claim_lunch", 0) or 0) else "—"
                    d_ok = "✅ ₹200" if int(getattr(r, "claim_dinner", 0) or 0) else "—"
                    day_amt = float(getattr(r, "day_amount", 0.0) or 0.0)
                    t_date = frappe.utils.escape_html(str(getattr(r, "travel_date", "") or ""))
                    rem_r = frappe.utils.escape_html(str(getattr(r, "remarks", "") or ""))
                    rows_html += (
                        f"<tr>"
                        f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:center;'>{idx_r}</td>"
                        f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;font-weight:600;'>{t_date}</td>"
                        f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:center;'>{b_ok}</td>"
                        f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:center;'>{l_ok}</td>"
                        f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:center;'>{d_ok}</td>"
                        f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:right;font-weight:700;color:#0f766e;'>₹ {day_amt:,.2f}</td>"
                        f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#475569;'>{rem_r}</td>"
                        f"</tr>"
                    )
            else:
                b_ok = "✅ ₹100" if int(getattr(doc, "claim_breakfast", 0) or 0) else "—"
                l_ok = "✅ ₹200" if int(getattr(doc, "claim_lunch", 0) or 0) else "—"
                d_ok = "✅ ₹200" if int(getattr(doc, "claim_dinner", 0) or 0) else "—"
                rows_html = (
                    f"<tr>"
                    f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:center;'>1</td>"
                    f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;font-weight:600;'>{pd_days} Day(s) Flat</td>"
                    f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:center;'>{b_ok}</td>"
                    f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:center;'>{l_ok}</td>"
                    f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:center;'>{d_ok}</td>"
                    f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;text-align:right;font-weight:700;color:#0f766e;'>₹ {pd_amt:,.2f}</td>"
                    f"<td style='padding:8px 10px;border-bottom:1px solid #e2e8f0;color:#475569;'>{frappe.utils.escape_html(pd_note or 'Standard Daily Food Per Diem')}</td>"
                    f"</tr>"
                )

            emp_disp = frappe.utils.escape_html(str(getattr(doc, "employee_name", "") or getattr(doc, "employee", "") or ""))
            note_banner = (
                f"<div style='margin-top:12px;padding:8px 12px;background:#fffbeb;border:1px solid #fde68a;border-radius:6px;font-size:12px;color:#92400e;'>"
                f"<b>Meals Provided / Remarks:</b> {frappe.utils.escape_html(pd_note)}</div>"
            ) if pd_note else ""

            pd_html = f"""
                <div style="background:#ffffff;border:1px solid #cbd5e1;border-radius:10px;padding:20px;max-width:780px;width:100%;margin:auto;text-align:left;box-shadow:0 4px 16px rgba(15,23,42,0.08);">
                    <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:2px solid #e2e8f0;padding-bottom:12px;margin-bottom:14px;">
                        <div>
                            <div style="font-size:11px;font-weight:700;text-transform:uppercase;color:#b45309;letter-spacing:0.5px;">🍽️ Daily Food Per Diem Policy Breakdown</div>
                            <div style="font-size:17px;font-weight:800;color:#0f172a;margin-top:2px;">{emp_disp} — {pd_days} Day(s)</div>
                        </div>
                        <div style="text-align:right;background:#ecfdf5;border:1px solid #a7f3d0;padding:8px 14px;border-radius:8px;">
                            <div style="font-size:10px;font-weight:700;color:#047857;text-transform:uppercase;">Total Per Diem</div>
                            <div style="font-size:18px;font-weight:800;color:#065f46;">₹ {pd_amt:,.2f}</div>
                        </div>
                    </div>
                    <table style="width:100%;border-collapse:collapse;font-size:12px;">
                        <thead>
                            <tr style="background:#f1f5f9;color:#334155;">
                                <th style="padding:8px 10px;text-align:center;">#</th>
                                <th style="padding:8px 10px;text-align:left;">Date / Scope</th>
                                <th style="padding:8px 10px;text-align:center;">Breakfast</th>
                                <th style="padding:8px 10px;text-align:center;">Lunch</th>
                                <th style="padding:8px 10px;text-align:center;">Dinner</th>
                                <th style="padding:8px 10px;text-align:right;">Day Total</th>
                                <th style="padding:8px 10px;text-align:left;">Remarks</th>
                            </tr>
                        </thead>
                        <tbody>{rows_html}</tbody>
                    </table>
                    {note_banner}
                    <div style="margin-top:12px;font-size:11px;color:#64748b;">
                        ℹ️ Per Diem is a fixed daily meal entitlement (Breakfast ₹100 + Lunch ₹200 + Dinner ₹200 = ₹500/day max) — no individual food bill required unless over limit.
                    </div>
                </div>
            """

            attachments.append({
                "source": "per_diem",
                "proof_type": "per_diem",
                "proof_label": "🍽️ Daily Food Per Diem",
                "row_idx": None,
                "merchant": f"Daily Food Per Diem ({pd_days} Days)",
                "vendor": getattr(doc, "employee_name", "") or "",
                "category": "Food Per Diem",
                "expense_head": "FOOD EXPENSES",
                "custom_ledger_name": "",
                "description": pd_note or f"Daily Food Per Diem for {pd_days} day(s)",
                "amount": round(pd_amt, 2),
                "date": str(getattr(doc, "posting_date", "") or ""),
                "bill_no": f"PER-DIEM-{pd_days}D",
                "file_url": "",
                "file_name": f"Per_Diem_{pd_days}_Days.html",
                "extension": ".html",
                "is_image": False,
                "is_pdf": False,
                "is_virtual_card": True,
                "per_diem_html": pd_html,
                "doctype": doctype,
                "docname": docname,
                "claim_name": docname,
            })

    return attachments


def _generate_missing_file_svg(file_name: str) -> bytes:
    clean_fn = "".join(c for c in file_name if c.isalnum() or c in (" ", ".", "_", "-"))
    svg_content = f"""<svg xmlns="http://www.w3.org/2000/svg" width="600" height="420" viewBox="0 0 600 420" style="background:#0f172a; font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;">
        <rect width="596" height="416" x="2" y="2" rx="14" fill="#1e293b" stroke="#334155" stroke-width="2"/>
        <g transform="translate(300, 130)">
            <circle cx="0" cy="0" r="44" fill="#334155" stroke="#475569" stroke-width="2"/>
            <text x="0" y="14" font-size="38" text-anchor="middle">📄</text>
        </g>
        <text x="300" y="215" font-size="18" font-weight="700" fill="#f87171" text-anchor="middle">Receipt File Missing on Disk</text>
        <rect x="80" y="235" width="440" height="34" rx="6" fill="#0f172a" stroke="#334155"/>
        <text x="300" y="258" font-size="13" font-family="monospace" font-weight="600" fill="#38bdf8" text-anchor="middle">{clean_fn}</text>
        <text x="300" y="300" font-size="12" fill="#94a3b8" text-anchor="middle">The physical file is missing from /files/ or /private/files/.</text>
    </svg>"""
    return svg_content.encode("utf-8")


@frappe.whitelist()
def view_receipt_file(file_url: str, doctype: Optional[str] = None, docname: Optional[str] = None):
    """
    Direct, permission-safe file streaming endpoint for AP Proof Gallery and Reviewers.
    Streams receipt images and PDFs cleanly (public and private) using raw inline bytes.
    """
    if not file_url:
        frappe.throw(_("File URL is required."))

    if doctype and docname and frappe.db.exists(doctype, docname):
        _check_document_permission(doctype, docname, ptype="read")

    target_path = _resolve_physical_file_path(file_url)
    clean_url = _unpack_raw_file_url(file_url)
    file_name = os.path.basename(clean_url) or "receipt"

    if not target_path:
        svg_bytes = _generate_missing_file_svg(file_name)
        frappe.response["filename"] = f"{os.path.splitext(file_name)[0]}_missing.svg"
        frappe.response["filecontent"] = svg_bytes
        frappe.response["type"] = "download"
        frappe.response["display_content_as"] = "inline"
        frappe.response["content_type"] = "image/svg+xml"
        return

    with open(target_path, "rb") as f:
        file_bytes = f.read()

    ext = os.path.splitext(target_path)[1].lower()
    is_pdf_bytes = file_bytes[:5] == b"%PDF-" or ext == ".pdf"

    if is_pdf_bytes:
        content_type = "application/pdf"
        if not file_name.lower().endswith(".pdf"):
            file_name = f"{file_name}.pdf"
    else:
        content_type, _enc = mimetypes.guess_type(target_path)
        if not content_type:
            content_type = f"image/{ext.lstrip('.')}" if ext in IMAGE_EXTENSIONS else "application/octet-stream"

    frappe.response["filename"] = file_name
    frappe.response["filecontent"] = file_bytes
    frappe.response["type"] = "download"
    frappe.response["display_content_as"] = "inline"
    frappe.response["content_type"] = content_type



def _short_zip_token(val: str, default: str = "File", max_len: int = 18) -> str:
    cleaned = "".join(c for c in str(val or "") if c.isalnum() or c in ("-", "_")).strip(" _-")
    if not cleaned:
        cleaned = default
    return cleaned[:max_len]


@frappe.whitelist()
def download_all_claim_attachments_zip(doctype: str, docname: str, folder_filter: str = "all") -> None:
    """
    Packages all attachments for a claim into an in-memory ZIP archive
    with human-readable, sanitized filenames and streams directly to client.
    """
    _check_document_permission(doctype, docname, ptype="read")

    attachments = get_all_claim_attachments(doctype, docname)
    if not attachments:
        frappe.throw(_("No receipt files or attachments found to download for this document."))

    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for idx, att in enumerate(attachments, start=1):
            norm_path = _resolve_physical_file_path(att["file_url"])
            if norm_path:
                ext = att["extension"] or ".png"
                short_merchant = _short_zip_token(att.get("merchant"), "Bill", 18)
                short_cat = _short_zip_token(att.get("category"), "Doc", 12)

                if att.get("row_idx"):
                    base_file = f"R{att['row_idx']}_{short_merchant}_{int(att.get('amount') or 0)}INR_{idx}{ext}"
                else:
                    base_file = f"{short_cat}_{short_merchant}_{idx}{ext}"

                ff = str(folder_filter or "all").strip().lower()
                if doctype in ("Admin Weekly Vendor Claim", "Vendor Invoice Claim"):
                    p_type_low = str(att.get("proof_type") or "").lower()
                    p_cat_low = str(att.get("category") or "").lower()
                    p_lbl_low = str(att.get("proof_label") or "").lower()
                    is_bank_proof = (p_type_low == "bank") or ("bank" in p_cat_low) or ("cheque" in p_cat_low) or ("bank" in p_lbl_low)
                    if ff == "bills" and is_bank_proof:
                        continue
                    if ff == "bank_details" and not is_bank_proof:
                        continue
                    folder_prefix = "Bank_Details" if is_bank_proof else "Bills"
                    archive_name = f"{folder_prefix}/{base_file}"
                else:
                    archive_name = base_file

                zip_file.write(norm_path, arcname=archive_name)

    zip_buffer.seek(0)
    zip_bytes = zip_buffer.getvalue()

    if not zip_bytes:
        frappe.throw(_("Could not read physical receipt files from disk."))

    clean_docname = docname.replace("/", "-")[:40]
    ff_suffix = {"bills": "_Bills", "bank_details": "_Bank_Details"}.get(str(folder_filter or "all").strip().lower(), "_Receipts")
    download_filename = f"{clean_docname}{ff_suffix}.zip"

    frappe.response["filename"] = download_filename
    frappe.response["filecontent"] = zip_bytes
    frappe.response["type"] = "download"


@frappe.whitelist()
def download_voucher_receipts_zip(voucher_type: Optional[str] = None, voucher_name: Optional[str] = None, doctype: Optional[str] = None, docname: Optional[str] = None, folder_filter: str = "all") -> None:
    """
    Direct endpoint called from Desk Form: Downloads ZIP containing all receipts for a claim/voucher.
    Accepts both (voucher_type, voucher_name) and (doctype, docname).
    """
    dt = voucher_type or doctype
    dn = voucher_name or docname
    if not dt or not dn:
        frappe.throw(_("Document Type and Document Name are required."))
    return download_all_claim_attachments_zip(dt, dn, folder_filter=folder_filter)


def _enrich_attachments_with_batch_meta(
    attachments: List[Dict[str, Any]],
    batch_name: Optional[str] = None
) -> Dict[str, Dict[str, Any]]:
    """Enriches attachments with Weekly Accounts Audit Batch row fields (Expense Head & JV #/Date)."""
    batch_items_meta: Dict[str, Dict[str, Any]] = {}
    if not batch_name or not frappe.db.exists("Weekly Accounts Audit Batch", batch_name):
        return batch_items_meta

    rows = frappe.get_all(
        "Weekly Accounts Audit Item",
        filters={"parent": batch_name},
        fields=["voucher_no", "expense_head", "jv_number", "jv_date", "status", "employee_name"],
    )
    for r in rows:
        if r.get("voucher_no"):
            batch_items_meta[r["voucher_no"]] = {
                "voucher_no": r["voucher_no"],
                "expense_head": r.get("expense_head") or "",
                "jv_number": r.get("jv_number") or "",
                "jv_date": str(r.get("jv_date") or ""),
                "status": r.get("status") or "",
                "employee_name": r.get("employee_name") or "",
            }

    for att in attachments:
        v_no = att.get("claim_name") or ""
        meta = batch_items_meta.get(v_no)
        if meta:
            att["batch_name"] = batch_name
            att["expense_head"] = meta["expense_head"]
            att["jv_number"] = meta["jv_number"]
            att["jv_date"] = meta["jv_date"]
            att["audit_status"] = meta["status"]
        else:
            att["batch_name"] = batch_name

    return batch_items_meta


@frappe.whitelist()
def get_claim_receipt_summary(
    claim_name: str,
    doctype: str = "Employee Reimbursement Claim",
    batch_name: Optional[str] = None
):
    """Returns structured list of attachments and receipts for a claim to populate audit modals."""
    attachments = get_all_claim_attachments(doctype=doctype, docname=claim_name)
    batch_meta = _enrich_attachments_with_batch_meta(attachments, batch_name)
    return {
        "claim_name": claim_name,
        "batch_name": batch_name,
        "batch_items_meta": batch_meta,
        "total_receipts": len(attachments),
        "attachments": attachments
    }


def _parse_claim_names_list(claim_names):
    chars = " '\"[]"
    if isinstance(claim_names, str):
        try:
            parsed = json.loads(claim_names)
            if isinstance(parsed, str):
                try:
                    parsed = json.loads(parsed)
                except Exception:
                    pass
            claim_names = parsed
        except Exception:
            if "," in claim_names:
                claim_names = [s.strip(chars) for s in claim_names.split(",") if s.strip(chars)]
            else:
                claim_names = [claim_names.strip(chars)]

    if not isinstance(claim_names, (list, tuple)):
        claim_names = [claim_names]

    cleaned = []
    for c in claim_names:
        if isinstance(c, (list, tuple)):
            cleaned.extend(_parse_claim_names_list(c))
        elif isinstance(c, str):
            c_str = c.strip()
            if c_str.startswith("[") and c_str.endswith("]"):
                try:
                    sub_list = json.loads(c_str)
                    cleaned.extend(_parse_claim_names_list(sub_list))
                    continue
                except Exception:
                    pass
            if "," in c_str and not frappe.db.exists("Employee Reimbursement Claim", c_str):
                for part in c_str.split(","):
                    p = part.strip(chars)
                    if p:
                        cleaned.append(p)
            elif c_str:
                cleaned.append(c_str.strip(chars))
        elif c:
            cleaned.append(str(c))
    return cleaned


@frappe.whitelist()
def get_multiple_claims_receipt_summary(
    claim_names=None,
    doctype: str = "Employee Reimbursement Claim",
    batch_name: Optional[str] = None
):
    """
    Returns aggregated list of attachments across multiple claims/vouchers
    for employee-level audit view in Weekly Accounts Audit Batch.
    """
    clean_claims = _parse_claim_names_list(claim_names)
    if not clean_claims:
        return {"total_receipts": 0, "attachments": [], "batch_items_meta": {}}

    all_attachments = []
    for c_name in clean_claims:
        if not c_name:
            continue
        try:
            atts = get_all_claim_attachments(doctype=doctype, docname=str(c_name))
            for a in atts:
                a["claim_name"] = str(c_name)
                all_attachments.append(a)
        except Exception as e:
            frappe.log_error(f"Error fetching attachments for claim {c_name}: {e}")

    batch_meta = _enrich_attachments_with_batch_meta(all_attachments, batch_name)

    return {
        "batch_name": batch_name,
        "batch_items_meta": batch_meta,
        "total_receipts": len(all_attachments),
        "attachments": all_attachments
    }


@frappe.whitelist()
def download_multiple_claims_receipts_zip(claim_names=None, label="Employee_Receipts", doctype="Employee Reimbursement Claim"):
    """
    Packages all attachments for multiple claims/vouchers into an in-memory ZIP archive
    organized by voucher number, and streams directly to the client.
    """
    clean_claims = _parse_claim_names_list(claim_names)
    if not clean_claims:
        frappe.throw(_("No vouchers specified for receipt download."))

    zip_buffer = io.BytesIO()
    site_path = frappe.get_site_path()
    total_files_added = 0

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for c_name in clean_claims:
            if not c_name:
                continue
            clean_v = str(c_name).replace("/", "-")
            try:
                attachments = get_all_claim_attachments(doctype, str(c_name))
            except Exception:
                attachments = []

            for idx, att in enumerate(attachments, start=1):
                raw_url = att.get("file_url")
                if not raw_url:
                    continue

                norm_path = _resolve_physical_file_path(raw_url)
                if norm_path:
                    ext = att.get("extension") or ".png"
                    short_merchant = _short_zip_token(att.get("merchant"), "Bill", 18)
                    archive_name = f"{clean_v[:30]}/R{idx}_{short_merchant}{ext}"
                    zip_file.write(norm_path, arcname=archive_name)
                    total_files_added += 1

        if total_files_added == 0:
            notice = "No physical receipt files or invoices were attached to vouchers: " + ", ".join(clean_claims) + "\n"
            zip_file.writestr("NO_RECEIPTS_ATTACHED.txt", notice)

    zip_buffer.seek(0)
    clean_label = _short_zip_token(label, "Receipts", 30)
    download_filename = f"{clean_label}_Receipts.zip"

    frappe.response["filename"] = download_filename
    frappe.response["filecontent"] = zip_buffer.getvalue()
    frappe.response["type"] = "download"

@frappe.whitelist()
def download_batch_merged_proofs_pdf(batch_name: Optional[str] = None, claim_names=None, label: Optional[str] = None):
    """
    Generates ONE single merged PDF containing all Employee Proof Details arranged strictly
    in S.No. order, with each employee's name, voucher #, remarks, Travel/Food split,
    Per Diem summary (if claimed), and all attached bill/receipt images & PDFs.
    """
    from pypdf import PdfReader, PdfWriter
    from PIL import Image
    import weasyprint

    ordered_entries = []  # List of dicts: {sno, voucher_no, employee_name, employee_id, amount, remarks}
    title_label = label or "Employee_Proofs"
    subtitle_line = ""

    if batch_name and frappe.db.exists("Weekly Accounts Audit Batch", batch_name):
        batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)
        title_label = batch.name
        week_lbl = getattr(batch, "week_number", "") or ""
        subtitle_line = f"{batch.company or ''}  |  {week_lbl}  |  Batch Date: {batch.batch_date or ''}"
        active_items = [
            it for it in (batch.items or [])
            if it.voucher_no and it.status not in ("Disputed / Returned", "Returned to Employee", "Returned to Receptionist")
        ]
        for sno, it in enumerate(active_items, start=1):
            ordered_entries.append({
                "sno": sno,
                "voucher_no": it.voucher_no,
                "employee_name": it.employee_name or "",
                "employee_id": it.employee_id or "",
                "amount": float(it.sanctioned_amount or it.claimed_amount or 0.0),
            })
    else:
        clean_claims = _parse_claim_names_list(claim_names)
        if not clean_claims:
            frappe.throw(_("Either a Weekly Accounts Audit Batch or list of claims is required."))
        for sno, c_name in enumerate(clean_claims, start=1):
            emp_name, emp_id, sanc = frappe.db.get_value(
                "Employee Reimbursement Claim", c_name, ["employee_name", "employee", "sanctioned_amount"]
            ) or ("", "", 0.0)
            ordered_entries.append({
                "sno": sno,
                "voucher_no": str(c_name),
                "employee_name": emp_name or "",
                "employee_id": emp_id or "",
                "amount": float(sanc or 0.0),
            })

    if not ordered_entries:
        frappe.throw(_("No active employee claims found to compile proofs."))

    from ap_automation.services.weekly_accounts_batch_service import _compute_voucher_expense_split

    def _html_to_pdf_bytes(html_str: str) -> bytes:
        return weasyprint.HTML(string=html_str).write_pdf()

    writer = PdfWriter()

    # 1. Build Cover / Index Table in S.No. Order
    index_rows_html = ""
    enriched_entries = []
    for ent in ordered_entries:
        c_doc = frappe.get_doc("Employee Reimbursement Claim", ent["voucher_no"])
        split = _compute_voucher_expense_split(c_doc)
        rem = (getattr(c_doc, "claim_remarks", None) or getattr(c_doc, "purpose_of_visit", None) or "").strip()
        ent["claim_doc"] = c_doc
        ent["split"] = split
        ent["remarks"] = rem
        enriched_entries.append(ent)

        index_rows_html += (
            f"<tr>"
            f"<td style='text-align:center;font-weight:700;'>{ent['sno']}</td>"
            f"<td><b>{frappe.utils.escape_html(ent['employee_name'])}</b><br><span style='color:#64748b;font-size:9pt;'>{frappe.utils.escape_html(ent['employee_id'])}</span></td>"
            f"<td style='font-size:9pt;'>{frappe.utils.escape_html(ent['voucher_no'])}</td>"
            f"<td style='font-size:9pt;'>{frappe.utils.escape_html(rem or '—')}</td>"
            f"<td style='text-align:right;'>₹ {split['travel_total']:,.2f}</td>"
            f"<td style='text-align:right;'>₹ {split['food_total']:,.2f}</td>"
            f"<td style='text-align:right;font-weight:700;'>₹ {ent['amount']:,.2f}</td>"
            f"</tr>"
        )

    cover_html = f"""<!DOCTYPE html>
    <html><head><meta charset="utf-8"><style>
        @page {{ size: A4 landscape; margin: 14mm; }}
        body {{ font-family: Arial, Helvetica, sans-serif; color: #0f172a; font-size: 10pt; }}
        h1 {{ font-size: 16pt; margin: 0 0 4px 0; color: #0f172a; }}
        .sub {{ font-size: 10pt; color: #475569; margin-bottom: 14px; }}
        table {{ width: 100%; border-collapse: collapse; }}
        th {{ background: #e2efda; color: #0f172a; padding: 7px 8px; border: 1px solid #94a3b8; font-size: 9.5pt; }}
        td {{ padding: 6px 8px; border: 1px solid #cbd5e1; vertical-align: top; }}
    </style></head><body>
        <h1>Employee Reimbursement Proofs Bundle — {frappe.utils.escape_html(title_label)}</h1>
        <div class="sub">{frappe.utils.escape_html(subtitle_line or 'Compiled in S.No. Order')}</div>
        <table>
            <thead>
                <tr>
                    <th style="width:6%;">S.No.</th>
                    <th style="width:18%;">Employee</th>
                    <th style="width:18%;">Voucher #</th>
                    <th style="width:25%;">Claim Remarks</th>
                    <th style="width:11%;">Travel (₹)</th>
                    <th style="width:11%;">Food (₹)</th>
                    <th style="width:11%;">Total (₹)</th>
                </tr>
            </thead>
            <tbody>{index_rows_html}</tbody>
        </table>
    </body></html>"""

    cover_reader = PdfReader(io.BytesIO(_html_to_pdf_bytes(cover_html)))
    for pg in cover_reader.pages:
        writer.add_page(pg)

    # 2. Append Each Employee's Banner + Per Diem (if any) + All Physical Receipts in Strict S.No. Order
    for ent in enriched_entries:
        c_doc = ent["claim_doc"]
        split = ent["split"]
        atts = get_all_claim_attachments("Employee Reimbursement Claim", ent["voucher_no"])

        pd_section_html = ""
        for a in atts:
            if a.get("is_virtual_card") and a.get("per_diem_html"):
                pd_section_html += f"<div style='margin-top:16px;'>{a['per_diem_html']}</div>"

        banner_html = f"""<!DOCTYPE html>
        <html><head><meta charset="utf-8"><style>
            @page {{ size: A4 portrait; margin: 16mm; }}
            body {{ font-family: Arial, Helvetica, sans-serif; color: #0f172a; font-size: 10pt; }}
            .card {{ border: 2px solid #0f172a; border-radius: 8px; padding: 16px; background: #f8fafc; }}
            .sno {{ display: inline-block; background: #0f172a; color: #ffffff; font-weight: 700; padding: 4px 12px; border-radius: 4px; font-size: 12pt; }}
            .meta {{ margin-top: 10px; line-height: 1.6; }}
            .pills {{ margin-top: 10px; }}
            .pill {{ display: inline-block; padding: 4px 10px; border-radius: 12px; font-size: 9.5pt; font-weight: 700; margin-right: 6px; background: #e2e8f0; }}
        </style></head><body>
            <div class="card">
                <span class="sno">S.No. {ent['sno']}</span>
                <h2 style="margin: 10px 0 4px 0;">{frappe.utils.escape_html(ent['employee_name'])} ({frappe.utils.escape_html(ent['employee_id'])})</h2>
                <div class="meta">
                    <b>Voucher #:</b> {frappe.utils.escape_html(ent['voucher_no'])}<br>
                    <b>Claim Remarks:</b> {frappe.utils.escape_html(ent['remarks'] or '—')}<br>
                    <b>Sanctioned Total:</b> ₹ {ent['amount']:,.2f}
                </div>
                <div class="pills">
                    <span class="pill" style="background:#e0f2fe;color:#0369a1;">Travel: ₹ {split['travel_total']:,.2f}</span>
                    <span class="pill" style="background:#fef3c7;color:#b45309;">Food: ₹ {split['food_total']:,.2f}</span>
                    <span class="pill" style="background:#ede9fe;color:#6d28d9;">Hotel/Other: ₹ {(split['hotel_total'] + split['other_total']):,.2f}</span>
                </div>
            </div>
            {pd_section_html}
        </body></html>"""

        b_reader = PdfReader(io.BytesIO(_html_to_pdf_bytes(banner_html)))
        for pg in b_reader.pages:
            writer.add_page(pg)

        for a in atts:
            raw_url = a.get("file_url")
            if not raw_url or a.get("is_virtual_card"):
                continue
            norm_path = _resolve_physical_file_path(raw_url)
            if not norm_path:
                continue
            ext = os.path.splitext(norm_path)[1].lower()
            try:
                if ext == ".pdf":
                    p_reader = PdfReader(norm_path)
                    for pg in p_reader.pages:
                        writer.add_page(pg)
                elif ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
                    with Image.open(norm_path) as im:
                        rgb_im = im.convert("RGB")
                        img_pdf_buf = io.BytesIO()
                        rgb_im.save(img_pdf_buf, format="PDF", resolution=120.0)
                        img_pdf_buf.seek(0)
                        im_reader = PdfReader(img_pdf_buf)
                        for pg in im_reader.pages:
                            writer.add_page(pg)
            except Exception as e:
                frappe.log_error(f"Merged PDF skipped corrupt file {norm_path}: {e}")

    out_buf = io.BytesIO()
    writer.write(out_buf)
    out_buf.seek(0)

    clean_name = _short_zip_token(title_label, "Proofs", 35)
    frappe.response["filename"] = f"{clean_name}_All_Proofs.pdf"
    frappe.response["filecontent"] = out_buf.getvalue()
    frappe.response["type"] = "download"


_EVENT_PROOF_SOURCES = (
    ("Event Advance Request", "Advances"),
    ("Event Expense Claim", "Expense_Claims"),
    ("Vendor Invoice Claim", "Vendor_Invoices"),
    ("Event Settlement", "Settlement"),
)


def _collect_event_linked_attachments(event_name: str) -> List[Dict[str, Any]]:
    """Collects readable receipts, quotes, and vendor invoices across all documents linked to an Event Master."""
    if not event_name or not frappe.db.exists("Event Master", event_name):
        raise APValidationError(f"Event Master '{event_name}' not found.")

    _check_document_permission("Event Master", event_name, ptype="read")

    aggregated: List[Dict[str, Any]] = []
    for src_dt, folder_name in _EVENT_PROOF_SOURCES:
        meta = frappe.get_meta(src_dt)
        if not meta or not meta.has_field("event"):
            continue
        names = frappe.get_all(
            src_dt,
            filters={"event": event_name, "docstatus": ["!=", 2]},
            pluck="name",
            order_by="creation asc",
        )
        for docname in names:
            if not frappe.has_permission(src_dt, ptype="read", doc=docname):
                continue
            try:
                atts = get_all_claim_attachments(src_dt, docname)
                for att in atts:
                    att["claim_doctype"] = src_dt
                    att["claim_name"] = docname
                    att["event_folder"] = folder_name
                    aggregated.append(att)
            except Exception as e:
                frappe.log_error(
                    f"Failed scanning event attachment on {src_dt} {docname}: {e}",
                    "Event Aggregated Attachments",
                )

    return aggregated


@frappe.whitelist()
def get_event_all_attachments(event_name: str) -> Dict[str, Any]:
    """Returns consolidated proof & receipt metadata across all Advances, Claims, Invoices, and Settlement for an Event."""
    attachments = _collect_event_linked_attachments(event_name)
    return {
        "event_name": event_name,
        "total_receipts": len(attachments),
        "attachments": attachments,
    }


@frappe.whitelist()
def download_event_all_attachments_zip(event_name: str) -> None:
    """Packages all readable proofs/receipts/quotes linked to an Event Master into a single structured ZIP."""
    attachments = _collect_event_linked_attachments(event_name)
    if not attachments:
        frappe.throw(_("No receipt files, quotes, or tax invoices found to download for this Event."))

    zip_buffer = io.BytesIO()
    seen_paths = set()
    files_added = 0

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for idx, att in enumerate(attachments, start=1):
            norm_path = _resolve_physical_file_path(att.get("file_url") or "")
            if not norm_path:
                continue
            ext = att.get("extension") or ".png"
            folder = _short_zip_token(att.get("event_folder"), "Proofs", 15)
            doc_folder = str(att.get("claim_name") or "Doc").replace("/", "-")[:25]
            short_merchant = _short_zip_token(att.get("merchant"), "Bill", 18)
            row_tag = f"R{att['row_idx']}_" if att.get("row_idx") else ""
            candidate_path = f"{folder}/{doc_folder}/{row_tag}{short_merchant}_{idx}{ext}"
            while candidate_path in seen_paths:
                candidate_path = f"{folder}/{doc_folder}/{row_tag}{short_merchant}_{idx}_{len(seen_paths)}{ext}"
            seen_paths.add(candidate_path)
            zip_file.write(norm_path, arcname=candidate_path)
            files_added += 1

    if files_added == 0:
        frappe.throw(_("Could not read physical receipt files from disk for this Event."))

    zip_buffer.seek(0)
    clean_event = str(event_name).replace("/", "-")[:35]
    frappe.response["filename"] = f"{clean_event}_Proofs.zip"
    frappe.response["filecontent"] = zip_buffer.getvalue()
    frappe.response["type"] = "download"


@frappe.whitelist()
def get_active_expense_heads():
    """Returns combined list of standard + active AP Expense Head Master entries (deduplicated)."""
    default_heads = [
        "STAFF WELFARE", "FOOD EXPENSES", "OFFICE EXPENSES", "OFFICE EXPENSES - GROCERY",
        "OFFICE EXPENSES - POOJA", "PRINTING & STATIONARY", "COURIER CHARGES",
        "POWER & FUEL EXPENSES", "TRAVEL EXPENSES", "OTHER EXPENSES", "OTHER / VENDOR LEDGER"
    ]
    heads = frappe.get_all(
        "AP Expense Head Master",
        filters={"is_active": 1},
        fields=["head_name", "category_group"],
        order_by="sort_order asc, head_name asc"
    )
    combined = list(default_heads)
    seen = {h.strip().upper() for h in combined}
    for h in heads:
        name = (h.get("head_name") or "").strip()
        if name and name.upper() not in seen:
            combined.append(name)
            seen.add(name.upper())
    return combined


@frappe.whitelist()
def create_or_edit_expense_head(head_name, is_active=1, description=None):
    """Allows Admin/Accounts to add or edit an Expense Head on the fly."""
    if not head_name or not head_name.strip():
        frappe.throw(_("Expense Head name cannot be empty."))

    clean_name = head_name.strip().upper()
    if frappe.db.exists("AP Expense Head Master", clean_name):
        doc = frappe.get_doc("AP Expense Head Master", clean_name)
        doc.is_active = int(is_active)
        if description is not None:
            doc.description = description
        doc.save(ignore_permissions=True)
        return {"status": "updated", "head_name": clean_name}
    else:
        doc = frappe.get_doc({
            "doctype": "AP Expense Head Master",
            "head_name": clean_name,
            "is_active": int(is_active),
            "description": description or "",
            "sort_order": 50
        })
        doc.insert(ignore_permissions=True)
        frappe.db.commit()
        return {"status": "created", "head_name": clean_name}


@frappe.whitelist()
def update_claim_row_expense_head(doctype, docname, row_idx, expense_head, custom_ledger_name=None):
    """
    Directly updates the Expenses of Head on a voucher row from the View Receipt modal or form.
    Maintains full audit integrity and updates child line item in DB.
    """
    row_idx = int(row_idx)
    if expense_head and str(expense_head).strip() and not frappe.db.exists("AP Expense Head Master", str(expense_head).strip()):
        try:
            frappe.get_doc({
                "doctype": "AP Expense Head Master",
                "head_name": str(expense_head).strip(),
                "is_active": 1,
                "sort_order": 50,
            }).insert(ignore_permissions=True)
        except Exception:
            pass
    doc = frappe.get_doc(doctype, docname)

    table_field = None
    for candidate in ["expense_lines", "vendor_lines", "expense_items", "reimbursement_lines", "items", "client_visit_legs"]:
        if hasattr(doc, candidate) and getattr(doc, candidate, None):
            table_field = candidate
            break

    if not table_field or not getattr(doc, table_field, None):
        frappe.throw(_(f"No expense rows found on {doctype} #{docname}."))

    rows = getattr(doc, table_field)
    target_row = None
    for r in rows:
        if getattr(r, "idx", 0) == row_idx:
            target_row = r
            break

    if not target_row and 0 <= row_idx - 1 < len(rows):
        target_row = rows[row_idx - 1]

    if not target_row:
        frappe.throw(_(f"Row #{row_idx} not found on {doctype} #{docname}."))

    old_head = getattr(target_row, "expense_head", "")
    clean_head = (expense_head or "").strip()
    target_row.expense_head = clean_head

    child_table = target_row.doctype
    meta = frappe.get_meta(child_table)
    update_vals = {}
    if meta.has_field("expense_head"):
        update_vals["expense_head"] = clean_head
    if custom_ledger_name and meta.has_field("custom_ledger_name"):
        target_row.custom_ledger_name = custom_ledger_name.strip()
        update_vals["custom_ledger_name"] = custom_ledger_name.strip()

    if update_vals:
        frappe.db.set_value(child_table, target_row.name, update_vals)

    # Sync to batch item if this claim is linked in a Weekly Accounts Audit Batch
    if doctype == "Employee Reimbursement Claim":
        batch_items = frappe.db.sql("""
            SELECT name FROM `tabWeekly Accounts Audit Item`
            WHERE voucher_no = %s
        """, (docname,), as_dict=True)
        for bi in batch_items:
            frappe.db.set_value("Weekly Accounts Audit Item", bi.name, "expense_head", clean_head, update_modified=False)

    user_name = frappe.session.user
    doc.add_comment(
        "Edit",
        f"Row #{row_idx} Expense Head updated from '{old_head}' to '{clean_head}' by {user_name} via Proof Gallery."
    )
    frappe.db.commit()

    return {
        "status": "success",
        "row_idx": row_idx,
        "new_head": clean_head,
        "message": f"Row #{row_idx} Expense Head updated to '{clean_head}'."
    }


@frappe.whitelist()
def get_active_expense_types(module_scope="All"):
    """Returns sorted list of active expense types, optionally filtered by module scope."""
    if module_scope == "Events":
        # Event Expense Item.expense_category is a strict Select field validated against these exact options.
        return [
            "Venue & Stage",
            "Productions",
            "Hi-Tec",
            "Promoters",
            "Per Diem",
            "Travel & Flights",
            "Local Conveyance",
            "Food & Catering",
            "Marketing & Collateral",
            "Stationery & Props",
            "Miscellaneous",
            "Incidentals",
            "Spot Booking (Income)",
        ]

    if module_scope and module_scope != "All":
        types = frappe.db.sql("""
            SELECT type_name, module_scope, sort_order, description
            FROM `tabAP Expense Type Master`
            WHERE is_active = 1 AND (module_scope = 'All' OR module_scope = %s OR module_scope IS NULL OR module_scope = '')
            ORDER BY sort_order ASC, type_name ASC
        """, (module_scope,), as_dict=True)
    else:
        types = frappe.get_all(
            "AP Expense Type Master",
            filters={"is_active": 1},
            fields=["type_name", "module_scope", "sort_order", "description"],
            order_by="sort_order asc, type_name asc"
        )

    if not types:
        return [
            "Tea & Refreshments", "Courier & Logistics", "Office Supplies & Stationery",
            "Repairs & Maintenance", "Local Conveyance", "Cleaning & Housekeeping", "Miscellaneous"
        ]
    return [t["type_name"] for t in types]


@frappe.whitelist()
def get_expense_type_records(module_scope="All"):
    """Returns all expense type records with their active status for management dialog."""
    if module_scope and module_scope != "All":
        records = frappe.db.sql("""
            SELECT name, type_name, module_scope, is_active, sort_order, description
            FROM `tabAP Expense Type Master`
            WHERE module_scope = 'All' OR module_scope = %s OR module_scope IS NULL OR module_scope = ''
            ORDER BY is_active DESC, sort_order ASC, type_name ASC
        """, (module_scope,), as_dict=True)
    else:
        records = frappe.get_all(
            "AP Expense Type Master",
            fields=["name", "type_name", "module_scope", "is_active", "sort_order", "description"],
            order_by="is_active desc, sort_order asc, type_name asc"
        )
    return records


@frappe.whitelist()
def create_or_edit_expense_type(type_name, module_scope="All", is_active=1, description=None, old_name=None):
    """Allows Admin/Accounts to add or edit an Expense Type on the fly."""
    if not type_name or not type_name.strip():
        frappe.throw(_("Expense Type name cannot be empty."))

    clean_name = type_name.strip()
    target_name = (old_name or clean_name).strip()

    if frappe.db.exists("AP Expense Type Master", target_name):
        doc = frappe.get_doc("AP Expense Type Master", target_name)
        if old_name and clean_name != old_name:
            doc.type_name = clean_name
        doc.module_scope = module_scope or "All"
        doc.is_active = int(is_active)
        if description is not None:
            doc.description = description
        doc.save(ignore_permissions=True)
        _sync_vendor_category_select_options()
        frappe.db.commit()
        return {"status": "updated", "type_name": doc.type_name}
    else:
        doc = frappe.get_doc({
            "doctype": "AP Expense Type Master",
            "type_name": clean_name,
            "module_scope": module_scope or "All",
            "is_active": int(is_active),
            "description": description or "",
            "sort_order": 50
        })
        doc.insert(ignore_permissions=True)
        _sync_vendor_category_select_options()
        frappe.db.commit()
        return {"status": "created", "type_name": clean_name}


@frappe.whitelist()
def delete_or_deactivate_expense_type(type_name, permanent=0):
    """Deactivates or deletes an Expense Type."""
    if not type_name:
        frappe.throw(_("Expense Type name is required."))

    clean_name = type_name.strip()
    if not frappe.db.exists("AP Expense Type Master", clean_name):
        frappe.throw(_(f"Expense Type '{clean_name}' does not exist."))

    if int(permanent) == 1:
        try:
            frappe.delete_doc("AP Expense Type Master", clean_name, ignore_permissions=True)
            frappe.db.commit()
            return {"status": "deleted", "type_name": clean_name}
        except Exception:
            frappe.db.set_value("AP Expense Type Master", clean_name, "is_active", 0)
            frappe.db.commit()
            return {"status": "deactivated", "type_name": clean_name, "fallback": True}
    else:
        frappe.db.set_value("AP Expense Type Master", clean_name, "is_active", 0)
        frappe.db.commit()
        return {"status": "deactivated", "type_name": clean_name}


@frappe.whitelist()
def update_claim_row_expense_type(doctype, docname, row_idx, expense_type):
    """
    Directly updates the Expense Type / Category / Head on a voucher row from the View Receipt modal or form.
    Maintains full audit integrity and updates child line item in DB.
    Supports Petty Cash, Admin Weekly Vendor Claims, Event Expense Claims, and Reimbursements.
    """
    row_idx = int(row_idx)
    doc = frappe.get_doc(doctype, docname)

    table_field = None
    for candidate in ["expense_lines", "vendor_lines", "expense_items", "reimbursement_lines", "items"]:
        if hasattr(doc, candidate) and getattr(doc, candidate, None):
            table_field = candidate
            break

    if not table_field or not getattr(doc, table_field, None):
        frappe.throw(_(f"No expense rows found on {doctype} #{docname}."))

    rows = getattr(doc, table_field)
    target_row = None
    for r in rows:
        if getattr(r, "idx", 0) == row_idx:
            target_row = r
            break

    if not target_row and 0 <= row_idx - 1 < len(rows):
        target_row = rows[row_idx - 1]

    if not target_row:
        frappe.throw(_(f"Row #{row_idx} not found on {doctype} #{docname}."))

    child_table = target_row.doctype
    meta = frappe.get_meta(child_table)
    clean_type = (expense_type or "").strip()

    EXPENSE_HEADS = [
        "STAFF WELFARE", "FOOD EXPENSES", "OFFICE EXPENSES", "OFFICE EXPENSES - GROCERY",
        "OFFICE EXPENSES - POOJA", "PRINTING & STATIONARY", "COURIER CHARGES",
        "POWER & FUEL EXPENSES", "TRAVEL EXPENSES", "OTHER EXPENSES", "OTHER / VENDOR LEDGER"
    ]
    is_head_match = clean_type.upper() in [h.upper() for h in EXPENSE_HEADS]

    # Dynamically find the appropriate column on the child table
    type_field = None
    if is_head_match and meta.has_field("expense_head"):
        type_field = "expense_head"
        clean_type = next(h for h in EXPENSE_HEADS if h.upper() == clean_type.upper())
    elif meta.has_field("expense_type"):
        type_field = "expense_type"
        # If Link to AP Expense Subtype Master, ensure target doc exists
        field_def = meta.get_field("expense_type")
        if field_def and field_def.fieldtype == "Link" and field_def.options == "AP Expense Subtype Master":
            if not frappe.db.exists("AP Expense Subtype Master", clean_type):
                cat = getattr(doc, "claim_category", "General Expense") or "General Expense"
                try:
                    frappe.get_doc({
                        "doctype": "AP Expense Subtype Master",
                        "subtype_name": clean_type,
                        "parent_claim_category": cat,
                        "is_active": 1
                    }).insert(ignore_permissions=True)
                except Exception:
                    pass
    elif meta.has_field("expense_category"):
        type_field = "expense_category"
    elif meta.has_field("vendor_category"):
        type_field = "vendor_category"
    elif meta.has_field("service_type"):
        type_field = "service_type"
    elif meta.has_field("expense_head"):
        type_field = "expense_head"
    else:
        for f in meta.fields:
            if f.fieldname in ("category", "claim_category", "type", "expense_type", "expense_category", "expense_head"):
                type_field = f.fieldname
                break

    if not type_field:
        frappe.throw(_(f"Could not find a valid category/type field on row of doctype '{child_table}'."))

    old_type = getattr(target_row, type_field, "")
    setattr(target_row, type_field, clean_type)

    frappe.db.set_value(child_table, target_row.name, type_field, clean_type)

    # Sync to batch item if this claim is linked in a Weekly Accounts Audit Batch
    if doctype == "Employee Reimbursement Claim" and type_field in ("expense_head", "expense_type"):
        batch_items = frappe.db.sql("""
            SELECT name FROM `tabWeekly Accounts Audit Item`
            WHERE voucher_no = %s
        """, (docname,), as_dict=True)
        for bi in batch_items:
            if type_field == "expense_head":
                frappe.db.set_value("Weekly Accounts Audit Item", bi.name, "expense_head", clean_type, update_modified=False)

    user_name = frappe.session.user
    label_text = meta.get_label(type_field) or type_field
    doc.add_comment(
        "Edit",
        f"Row #{row_idx} {label_text} updated from '{old_type}' to '{clean_type}' by {user_name} via Proof Gallery."
    )
    frappe.db.commit()

    return {
        "status": "success",
        "row_idx": row_idx,
        "field": type_field,
        "new_type": clean_type,
        "message": f"Row #{row_idx} {label_text} updated to '{clean_type}'."
    }


def seed_expense_types():
    """Seeds default standard expense types for all modules into AP Expense Type Master."""
    types = [
        # Petty Cash
        {"type_name": "Tea & Refreshments", "module_scope": "Petty Cash", "sort_order": 10},
        {"type_name": "Courier & Logistics", "module_scope": "Petty Cash", "sort_order": 20},
        {"type_name": "Office Supplies & Stationery", "module_scope": "Petty Cash", "sort_order": 30},
        {"type_name": "Repairs & Maintenance", "module_scope": "Petty Cash", "sort_order": 40},
        {"type_name": "Local Conveyance", "module_scope": "Petty Cash", "sort_order": 50},
        {"type_name": "Cleaning & Housekeeping", "module_scope": "Petty Cash", "sort_order": 60},
        {"type_name": "Miscellaneous", "module_scope": "Petty Cash", "sort_order": 70},

        # Admin Weekly Vendor Claims
        {"type_name": "Housekeeping", "module_scope": "Admin Weekly Vendor Claims", "sort_order": 110},
        {"type_name": "Pantry", "module_scope": "Admin Weekly Vendor Claims", "sort_order": 120},
        {"type_name": "Courier", "module_scope": "Admin Weekly Vendor Claims", "sort_order": 130},
        {"type_name": "Stationery", "module_scope": "Admin Weekly Vendor Claims", "sort_order": 140},
        {"type_name": "Printing", "module_scope": "Admin Weekly Vendor Claims", "sort_order": 150},
        {"type_name": "IT Hardware", "module_scope": "Admin Weekly Vendor Claims", "sort_order": 160},
        {"type_name": "Security & Facility", "module_scope": "Admin Weekly Vendor Claims", "sort_order": 170},
        {"type_name": "Office Supplies", "module_scope": "Admin Weekly Vendor Claims", "sort_order": 180},

        # Events
        {"type_name": "Venue & Stage", "module_scope": "Events", "sort_order": 210},
        {"type_name": "Productions", "module_scope": "Events", "sort_order": 212},
        {"type_name": "Hi-Tec", "module_scope": "Events", "sort_order": 214},
        {"type_name": "Promoters", "module_scope": "Events", "sort_order": 216},
        {"type_name": "Per Diem", "module_scope": "Events", "sort_order": 218},
        {"type_name": "Travel & Flights", "module_scope": "Events", "sort_order": 220},
        {"type_name": "Local Conveyance", "module_scope": "Events", "sort_order": 225},
        {"type_name": "Food & Catering", "module_scope": "Events", "sort_order": 230},
        {"type_name": "Marketing & Collateral", "module_scope": "Events", "sort_order": 240},
        {"type_name": "Stationery & Props", "module_scope": "Events", "sort_order": 250},
        {"type_name": "Miscellaneous", "module_scope": "Events", "sort_order": 255},
        {"type_name": "Incidentals", "module_scope": "Events", "sort_order": 260},
        {"type_name": "Spot Booking (Income)", "module_scope": "Events", "sort_order": 270},

        # General / Reimbursements / Invoices
        {"type_name": "Food & Meals", "module_scope": "Employee Reimbursements", "sort_order": 310},
        {"type_name": "Travel & Conveyance", "module_scope": "Employee Reimbursements", "sort_order": 320},
        {"type_name": "Client Entertainment", "module_scope": "Employee Reimbursements", "sort_order": 330},
        {"type_name": "Accommodation & Hotel", "module_scope": "Employee Reimbursements", "sort_order": 340},
        {"type_name": "Professional Fees", "module_scope": "Vendor Invoices", "sort_order": 410},
        {"type_name": "IT & Cloud Services", "module_scope": "Vendor Invoices", "sort_order": 420},
    ]

    count = 0
    for t in types:
        name = t["type_name"]
        if not frappe.db.exists("AP Expense Type Master", name):
            doc = frappe.get_doc({
                "doctype": "AP Expense Type Master",
                "type_name": name,
                "module_scope": t["module_scope"],
                "sort_order": t["sort_order"],
                "is_active": 1,
                "description": f"Standard expense type for {t['module_scope']}"
            })
            doc.insert(ignore_permissions=True)
            count += 1

    frappe.db.commit()
    return f"Seeded {count} new expense types."


def _sync_vendor_category_select_options():
    """Keeps Admin Vendor Claim Item & Vendor Invoice Item vendor_category Select options synced with AP Expense Type Master."""
    try:
        base_opts = [
            "Housekeeping", "Pantry", "Courier", "Stationery", "Printing",
            "Repairs & Maintenance", "Office Supplies", "IT Hardware",
            "Security & Facility", "Miscellaneous",
            "Tea & Refreshments", "Courier & Logistics",
            "Office Supplies & Stationery", "Local Conveyance",
            "Cleaning & Housekeeping",
        ]
        master_opts = frappe.get_all("AP Expense Type Master", filters={"is_active": 1}, pluck="name") or []
        merged = []
        for o in base_opts + master_opts:
            val = (o or "").strip()
            if val and val not in merged:
                merged.append(val)
        opt_str = "\n".join(merged)
        for dt in ("Admin Vendor Claim Item", "Vendor Invoice Item"):
            if not frappe.db.exists("DocType", dt):
                continue
            ps_name = f"{dt}-vendor_category-options"
            if frappe.db.exists("Property Setter", ps_name):
                frappe.db.set_value("Property Setter", ps_name, "value", opt_str)
            else:
                frappe.get_doc({
                    "doctype": "Property Setter",
                    "doctype_or_field": "DocField",
                    "doc_type": dt,
                    "field_name": "vendor_category",
                    "property": "options",
                    "property_type": "Text",
                    "value": opt_str,
                }).insert(ignore_permissions=True)
            frappe.clear_cache(doctype=dt)
    except Exception:
        pass


@frappe.whitelist()
def update_claim_row_company_voucher(
    doctype: str,
    docname: str,
    row_idx: int,
    company_voucher_no: str = "",
    company_voucher_date: str = "",
) -> Dict[str, Any]:
    """
    Allows Accounts L1 & Accounts Director to set/update Company Voucher # and Date
    on a Vendor Invoice Claim or Admin Weekly Vendor Claim row directly from Audit Proofs.
    """
    user = frappe.session.user
    roles = set(frappe.get_roles(user))
    allowed_roles = {
        "Accounts L1 Auditor",
        "Accounts User",
        "Accounts Manager",
        "Accounts Director",
        "AP Director",
        "System Manager",
    }
    if user != "Administrator" and not (roles & allowed_roles):
        frappe.throw(
            _("Only Accounts L1 and Accounts Director can edit Company Voucher # and Company Voucher Date."),
            frappe.PermissionError,
        )

    if doctype not in ("Vendor Invoice Claim", "Admin Weekly Vendor Claim"):
        frappe.throw(_("Company Voucher # is only supported on Vendor Invoice Claim and Admin Weekly Vendor Claim."))

    row_idx = int(row_idx)
    doc = frappe.get_doc(doctype, docname)
    table_field = "items" if doctype == "Vendor Invoice Claim" else "vendor_lines"
    rows = getattr(doc, table_field, None) or []

    target_row = next((r for r in rows if getattr(r, "idx", 0) == row_idx), None)
    if not target_row and 0 <= row_idx - 1 < len(rows):
        target_row = rows[row_idx - 1]
    if not target_row:
        frappe.throw(_(f"Row #{row_idx} not found on {doctype} #{docname}."))

    clean_no = (company_voucher_no or "").strip()
    clean_dt = (company_voucher_date or "").strip() or None

    frappe.db.set_value(
        target_row.doctype,
        target_row.name,
        {
            "company_voucher_no": clean_no,
            "company_voucher_date": clean_dt,
        },
        update_modified=True,
    )
    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "row_idx": row_idx,
        "company_voucher_no": clean_no,
        "company_voucher_date": str(clean_dt or ""),
    }
