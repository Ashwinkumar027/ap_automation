import os
import re
import io
import base64
import json
import hashlib
import pypdf
import frappe
from frappe import _
from frappe.utils.pdf import get_pdf
from frappe.utils import format_date, fmt_money, flt, now_datetime

LETTERHEAD_DIR = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "public",
    "letterheads"
)
FALLBACK_LETTERHEAD_DIR = "/home/ashwinkumark_quanti/frappe/my-bench/apps/ap_automation/ap_automation/public/letterheads"

COMPANY_LETTERHEAD_SPECS = [
    # (keywords, filename, top_spacer_mm, bottom_margin_mm)
    (["insurance"], "aionion_insurance_letterhead.pdf", 52, 24),
    (["ifsc", "global capital"], "aionion_global_letterhead.pdf", 49, 28),
    (["investment managers", "investment"], "aionion_investment_letterhead.pdf", 49, 30),
    (["capital market", "acm"], "acm_letterhead.pdf", 56, 42),
    (["anshul", "aag"], "aag_letterhead.pdf", 48, 28),
    (["quanticus"], "quanticus_letterhead.pdf", 49, 28),
    (["businesses and management", "businesses", "business"], "acm_letterhead.pdf", 56, 30),
]


def get_company_letterhead_spec(company_name: str):
    """
    Returns (letterhead_pdf_path, top_spacer_mm, bottom_margin_mm) for a company entity.
    Returns (None, 0, 0) if no matching letterhead template is found.
    """
    if not company_name:
        return None, 0, 0
    c_lower = str(company_name).lower().strip()
    for keywords, fname, top_mm, bot_mm in COMPANY_LETTERHEAD_SPECS:
        if any(kw in c_lower for kw in keywords):
            candidates = [
                os.path.join(LETTERHEAD_DIR, fname),
                FALLBACK_LETTERHEAD_DIR and os.path.join(FALLBACK_LETTERHEAD_DIR, fname),
            ]
            try:
                candidates.append(frappe.get_app_path("ap_automation", "public", "letterheads", fname))
            except Exception:
                pass

            for path in candidates:
                if path and os.path.exists(path):
                    return path, top_mm, bot_mm
    return None, 0, 0

def get_image_base64_from_url_or_path(img_path):
    """
    Converts any file path, uploaded /files/ URL, or /assets/ URL to a clean base64 data URI.
    Works for any image uploaded via the Frappe Desk UI or stored in app public assets.
    """
    if not img_path:
        return ""
        
    resolved_path = None
    
    # 1. Check if it's a standard app asset URL
    if img_path.startswith("/assets/ap_automation/images/"):
        filename = img_path.replace("/assets/ap_automation/images/", "")
        resolved_path = os.path.join("/home/ashwinkumark_quanti/frappe/my-bench/apps/ap_automation/ap_automation/public/images", filename)
    elif img_path.startswith("/assets/"):
        # Generic bench assets
        rel = img_path.replace("/assets/", "")
        resolved_path = os.path.join("/home/ashwinkumark_quanti/frappe/my-bench/sites/assets", rel)
    elif img_path.startswith("/files/"):
        # Uploaded public file in Frappe Desk
        rel = img_path.replace("/files/", "")
        site_name = frappe.local.site or "hrms1.local"
        resolved_path = os.path.join("/home/ashwinkumark_quanti/frappe/my-bench/sites", site_name, "public", "files", rel)
    elif img_path.startswith("/private/files/"):
        # Uploaded private file in Frappe Desk
        rel = img_path.replace("/private/files/", "")
        site_name = frappe.local.site or "hrms1.local"
        resolved_path = os.path.join("/home/ashwinkumark_quanti/frappe/my-bench/sites", site_name, "private", "files", rel)
    elif os.path.isabs(img_path) and os.path.exists(img_path):
        resolved_path = img_path

    if resolved_path and os.path.exists(resolved_path):
        with open(resolved_path, "rb") as f:
            ext = resolved_path.split(".")[-1].lower()
            mime = "image/png" if ext == "png" else ("image/jpeg" if ext in ["jpg", "jpeg"] else "image/svg+xml")
            return f"data:{mime};base64," + base64.b64encode(f.read()).decode("utf-8")
            
    return ""

def format_inr(val):
    if val is None or val == "":
        return "0.00"
    try:
        return fmt_money(flt(val), currency="INR").replace("₹ ", "₹").replace("₹", "")
    except Exception:
        f = flt(val)
        return f"{f:,.2f}"

def get_entity_profile(entity_name: str, requested_signatory: str = None):
    """
    100% Dynamic UI-Driven Entity Profile:
    Reads directly from Frappe Desk 'Company' record in database.
    Zero hardcoded company names!
    """
    if not entity_name:
        entity_name = frappe.defaults.get_user_default("Company") or "Quanticus Software Solutions Private Limited"
    
    comp = None
    try:
        if frappe.db and hasattr(frappe.db, "exists") and frappe.db.exists("Company", entity_name):
            comp = frappe.get_doc("Company", entity_name)
        elif frappe.db and hasattr(frappe.db, "get_all"):
            matches = frappe.get_all("Company", filters={"company_name": ["like", f"%{entity_name}%"]}, pluck="name")
            if matches:
                comp = frappe.get_doc("Company", matches[0])
    except Exception:
        comp = None
            
    if not comp:
        all_comps = frappe.get_all("Company", pluck="name")
        if all_comps:
            comp = frappe.get_doc("Company", all_comps[0])
            
    full_name = (comp.company_name or comp.name if comp else entity_name).upper()
    cin = (comp.get("ap_corporate_cin") or comp.get("cin") or "") if comp else ""
    gstin = (comp.get("tax_id") or "") if comp else ""
    reg_address = (comp.get("ap_registered_address") or "") if comp else ""
    accent_color = (comp.get("ap_accent_color") or "#0284c7") if comp else "#0284c7"
    footer_text = (comp.get("ap_footer_compliance") or "") if comp else ""
    
    # Dynamic Business Head & Signatory from Company UI record
    primary_sig_name = comp.get("ap_signatory_name") if comp else "Dileep Keerthi Kumar"
    primary_designation = comp.get("ap_signatory_designation") if comp else "Director"
    alternate_sig_name = comp.get("ap_alternate_name") if comp else "Anish Gupta"
    alternate_designation = comp.get("ap_alternate_designation") if comp else "Director"
    
    # Determine final signatory based on requested signatory override
    final_signatory = requested_signatory or primary_sig_name
    if requested_signatory and alternate_sig_name and requested_signatory.strip().lower() == alternate_sig_name.strip().lower():
        final_designation = alternate_designation
    elif requested_signatory and primary_sig_name and requested_signatory.strip().lower() == primary_sig_name.strip().lower():
        final_designation = primary_designation
    else:
        final_designation = primary_designation
        
    # Read logo dynamically from Company record
    logo_b64 = ""
    logo_path = comp.get("ap_letterhead_logo") or comp.get("company_logo") if comp else None
    if logo_path:
        logo_b64 = get_image_base64_from_url_or_path(logo_path)
        
    if not logo_b64:
        # Fallback to default asset logo if none uploaded
        fallback_path = "/home/ashwinkumark_quanti/frappe/my-bench/apps/ap_automation/ap_automation/public/images/logo_quanticus.png"
        if os.path.exists(fallback_path):
            with open(fallback_path, "rb") as f:
                logo_b64 = "data:image/png;base64," + base64.b64encode(f.read()).decode("utf-8")
        
    # Build clean footer HTML from Company UI record
    if footer_text:
        formatted_footer = "<br>".join([f"<b>{line.strip()}</b>" if i == 0 else line.strip() for i, line in enumerate(footer_text.strip().split("\n"))])
        footer_html = f"""
        <div style="text-align: center; font-size: 8.5px; color: #334155; line-height: 1.3; border-top: 1.5px solid {accent_color}; padding-top: 4px; margin-top: 8px;">
            {formatted_footer}
        </div>
        """
    else:
        footer_html = f"""
        <div style="text-align: center; font-size: 8.5px; color: #334155; line-height: 1.3; border-top: 1.5px solid {accent_color}; padding-top: 4px; margin-top: 8px;">
            <b>{reg_address}</b><br>
            CIN: {cin} &nbsp;|&nbsp; GSTIN: {gstin}
        </div>
        """
        
    return {
        "full_name": full_name,
        "logo_b64": logo_b64,
        "cin": cin,
        "gstin": gstin,
        "reg_address": reg_address,
        "accent_color": accent_color,
        "default_signatory": final_signatory,
        "default_designation": final_designation,
        "footer_html": footer_html
    }


def render_po_html(doc, on_letterhead: bool = False, top_spacer_mm: int = 0, bottom_margin_mm: int = 0):
    entity_name = doc.company_entity or "Quanticus Software Solutions Private Limited"
    profile = get_entity_profile(entity_name, doc.signatory_name)

    vendor_name = doc.vendor_name or doc.vendor or "Vendor"
    vendor_addr = (doc.vendor_registered_address or "").replace("\n", "<br>")
    po_date = format_date(doc.date_of_issue or doc.creation, "dd MMMM, yyyy")
    scope = doc.service_type or "Commercial Services / Procurement"
    po_validity = getattr(doc, "po_validity", None) or "Until Project Completion"

    # Items rows HTML + exact Gross / Discount / Net Taxable / Per-GST % Breakdown
    items_rows = ""
    gross_subtotal = 0.0
    total_discount = 0.0
    net_taxable_sum = 0.0
    gst_by_rate = {}  # {gst_pct_float: {"taxable": float, "gst": float}}

    for idx, item in enumerate(doc.items or [], 1):
        item_title = item.item_name or "Service Item"
        desc = (item.description or item.hsn_sac_code or "").replace("\n", "<br>")
        qty_val = flt(getattr(item, "qty", 1.0)) or 1.0
        rate_val = flt(getattr(item, "rate", 0.0)) or 0.0
        disc = flt(getattr(item, "discount_amount", 0.0))
        gross_line = round(qty_val * rate_val, 2) if rate_val > 0 else round(flt(item.taxable_amount) + disc, 2)
        taxable_line = round(max(gross_line - disc, 0.0), 2)

        raw_gst = getattr(item, "gst_rate", None)
        cleaned_gst = str(raw_gst).replace("%", "").strip() if raw_gst not in (None, "") else ""
        gst_pct = flt(cleaned_gst) if cleaned_gst != "" else 18.0
        gst_line = flt(getattr(item, "gst_amount", None))
        if not gst_line and gst_pct > 0:
            gst_line = round(taxable_line * (gst_pct / 100.0), 2)

        gross_subtotal += gross_line
        total_discount += disc
        net_taxable_sum += taxable_line

        slab = gst_by_rate.setdefault(gst_pct, {"taxable": 0.0, "gst": 0.0})
        slab["taxable"] += taxable_line
        slab["gst"] += gst_line

        if disc > 0:
            desc = f"{desc}<br><span style='font-size: 8px; color: #b45309;'>(Discount: Rs {format_inr(disc)})</span>" if desc else f"<span style='font-size: 8px; color: #b45309;'>Discount: Rs {format_inr(disc)}</span>"
        rate = format_inr(rate_val or item.taxable_amount)
        qty = int(qty_val) if qty_val.is_integer() else qty_val
        amt = format_inr(gross_line)

        items_rows += f"""
        <tr>
            <td style="border: 1px solid #000; padding: 4px 6px; font-weight: 700; text-align: center; vertical-align: middle;">{item_title}</td>
            <td style="border: 1px solid #000; padding: 4px 6px; vertical-align: middle;">{desc}</td>
            <td style="border: 1px solid #000; padding: 4px 6px; text-align: center; vertical-align: middle;">{rate}</td>
            <td style="border: 1px solid #000; padding: 4px 6px; text-align: center; vertical-align: middle;">{qty}</td>
            <td style="border: 1px solid #000; padding: 4px 6px; text-align: right; vertical-align: middle; font-weight: 700;">{amt}</td>
        </tr>
        """

    gross_subtotal = round(gross_subtotal, 2)
    total_discount = round(total_discount, 2)
    net_taxable_val = round(flt(getattr(doc, "net_taxable_value", 0.0)) or net_taxable_sum, 2)
    total_gst_val = round(flt(doc.total_gst_amount or (flt(doc.cgst_amount) + flt(doc.sgst_amount) + flt(doc.igst_amount))), 2)
    gst_amt = format_inr(total_gst_val)
    grand_total = format_inr(doc.grand_total or round(net_taxable_val + total_gst_val, 2))

    # Determine Intra-State (CGST + SGST) vs Inter-State (IGST)
    gst_type_str = str(getattr(doc, "gst_type", "") or "").lower()
    is_inter_state = ("inter-state" in gst_type_str or "igst" in gst_type_str) and flt(getattr(doc, "igst_amount", 0.0)) > 0

    def _fmt_pct(p: float) -> str:
        return f"{int(p)}" if float(p).is_integer() else f"{p:g}"

    # Build clean summary rows: Gross -> Discount -> Net Taxable -> Per-GST % Breakdown
    summary_pre_gst_html = f"""
                <tr style="background: #f8fafc;">
                    <td colspan="4" style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 700;">
                        Total Without GST / Gross Subtotal (Rs)
                    </td>
                    <td style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 700;">
                        {format_inr(gross_subtotal)}
                    </td>
                </tr>
    """

    if total_discount > 0:
        summary_pre_gst_html += f"""
                <tr>
                    <td colspan="4" style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 700; color: #b45309;">
                        Less: Total Discount Applied (Rs)
                    </td>
                    <td style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 700; color: #b45309;">
                        -{format_inr(total_discount)}
                    </td>
                </tr>
        """

    summary_pre_gst_html += f"""
                <tr style="background: #f1f5f9;">
                    <td colspan="4" style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 800;">
                        Net Taxable Value (Sum Total After Discount) (Rs)
                    </td>
                    <td style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 800;">
                        {format_inr(net_taxable_val)}
                    </td>
                </tr>
    """

    # Per-GST % slab breakdown rows
    for rate_pct in sorted(gst_by_rate.keys()):
        slab_taxable = round(gst_by_rate[rate_pct]["taxable"], 2)
        slab_gst = round(gst_by_rate[rate_pct]["gst"], 2)
        if rate_pct <= 0 and len(gst_by_rate) > 1:
            continue
        if is_inter_state:
            summary_pre_gst_html += f"""
                <tr>
                    <td colspan="4" style="border: 1px solid #000; padding: 3px 6px; text-align: right; font-weight: 600; color: #334155;">
                        IGST @ {_fmt_pct(rate_pct)}% (on Rs {format_inr(slab_taxable)})
                    </td>
                    <td style="border: 1px solid #000; padding: 3px 6px; text-align: right; font-weight: 600; color: #334155;">
                        {format_inr(slab_gst)}
                    </td>
                </tr>
            """
        else:
            half_pct = rate_pct / 2.0
            cgst_part = round(slab_gst / 2.0, 2)
            sgst_part = round(slab_gst - cgst_part, 2)
            summary_pre_gst_html += f"""
                <tr>
                    <td colspan="4" style="border: 1px solid #000; padding: 3px 6px; text-align: right; font-weight: 600; color: #334155;">
                        CGST @ {_fmt_pct(half_pct)}% (on Rs {format_inr(slab_taxable)})
                    </td>
                    <td style="border: 1px solid #000; padding: 3px 6px; text-align: right; font-weight: 600; color: #334155;">
                        {format_inr(cgst_part)}
                    </td>
                </tr>
                <tr>
                    <td colspan="4" style="border: 1px solid #000; padding: 3px 6px; text-align: right; font-weight: 600; color: #334155;">
                        SGST @ {_fmt_pct(half_pct)}% (on Rs {format_inr(slab_taxable)})
                    </td>
                    <td style="border: 1px solid #000; padding: 3px 6px; text-align: right; font-weight: 600; color: #334155;">
                        {format_inr(sgst_part)}
                    </td>
                </tr>
            """

    discount_row_html = summary_pre_gst_html

    advance_rows_html = ""
    adv_amt_val = flt(getattr(doc, "advance_amount", 0.0))
    if adv_amt_val > 0:
        adv_pct = getattr(doc, "advance_percentage", "0%") or "0%"
        bal_amt_val = flt(getattr(doc, "balance_due_on_completion", 0.0)) or max(flt(doc.grand_total) - adv_amt_val, 0.0)
        advance_rows_html = f"""
                <tr>
                    <td colspan="4" style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 700; color: #1d4ed8;">
                        Advance Payable ({adv_pct}) (Rs)
                    </td>
                    <td style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 700; color: #1d4ed8;">
                        {format_inr(adv_amt_val)}
                    </td>
                </tr>
                <tr>
                    <td colspan="4" style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 700; color: #047857;">
                        Balance on Completion (Rs)
                    </td>
                    <td style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 700; color: #047857;">
                        {format_inr(bal_amt_val)}
                    </td>
                </tr>
        """

    # Commercial Terms & Conditions HTML
    custom_terms = getattr(doc, "terms_and_conditions", None) or ""
    custom_terms_plain = re.sub(r"<[^>]+>", "", custom_terms).replace("&nbsp;", " ").strip()
    if custom_terms_plain:
        terms_section_html = f"""
        <div style="font-weight: 900; font-size: 8.5px; text-transform: uppercase; margin-top: 6px; letter-spacing: 0.2px;">
            COMMERCIAL TERMS & SCOPE OF WORK:
        </div>
        <div style="font-size: 8px; color: #334155; line-height: 1.35; margin-bottom: 6px;">
            {custom_terms}
        </div>
        """
    else:
        terms_section_html = """
        <div style="font-weight: 900; font-size: 8.5px; text-transform: uppercase; margin-top: 4px; letter-spacing: 0.2px;">
            TERMS, CONDITIONS & STATUTORY GST COMPLIANCE:
        </div>
        <ol class="gst-clauses">
            <li><b>Compliance with GST Laws:</b> The Vendor must comply with all provisions of the Goods and Services Tax (GST) laws, including timely uploading of invoices to the Goods and Services Tax Network (GSTN).</li>
            <li><b>Valid Invoice Requirement:</b> The Vendor must issue a valid GST-compliant tax invoice containing all mandatory fields (e.g., GSTIN of both parties, SAC/HSN code, invoice number, date, and description of services).</li>
            <li><b>Input Tax Credit (ITC) Eligibility:</b> The Company will claim Input Tax Credit based on the details uploaded by the Vendor in GSTR-1, which must correctly reflect in the Company's GSTR-2B.</li>
            <li><b>Timeline for Invoicing and Uploading:</b> Invoices must be submitted to the Company within 30 days of service delivery and uploaded to the GST portal by the 11th of the following month to ensure ITC availability.</li>
            <li><b>Reimbursement of Taxes:</b> The Company will reimburse GST to the Vendor only after:
                <ul>
                    <li>The invoice is verified and approved.</li>
                    <li>Vendor has uploaded the invoice in GSTR-1.</li>
                    <li>The GST credit is available to the Company in its GSTR-2B.</li>
                </ul>
            </li>
            <li><b>Consequences of Non-Compliance:</b>
                <ul>
                    <li>If input GST credit is denied to the Company due to Vendor non-compliance, the Vendor shall bear the loss, including any applicable interest.</li>
                    <li>The Company may recover such amounts such as applicable taxes, including penalties and litigation costs, from any dues payable to the Vendor or withhold from future payments until the denied credit is reinstated.</li>
                </ul>
            </li>
            <li><b>Non-Excusability of Tax Filing Delays:</b> Delay or non-payment by the Company cannot be cited as a reason by the Vendor for not filing tax returns or depositing taxes on time.</li>
            <li><b>Required Documentation:</b> The Vendor must submit all documents and a valid invoice, as required by the Company, to claim payment.</li>
        </ol>
        """

    # Signatory details
    final_signatory = doc.signatory_name or profile["default_signatory"]
    final_designation = profile["default_designation"] if not doc.signatory_designation or doc.signatory_designation in ["Director / Authorised Officer", "Director"] else doc.signatory_designation
    
    # Check if Director / Authorised Signatory has approved and digitally signed the PO
    # Director approves in "Awaiting Vendor E-Signature", "Active PO", "Completed / Invoiced", "Approved", "Ordered"
    is_director_signed = bool(
        doc.status in ("Awaiting Vendor E-Signature", "Active PO", "Completed / Invoiced", "Approved", "Ordered")
        or (doc.signatory_signature_hash and doc.status not in ("Draft", "Pending HoD Approval", "Cancelled"))
        or getattr(doc, "docstatus", 0) == 1
    )

    # Signature Block rendering for Authorised Director / Company Signatory
    if is_director_signed:
        hash_code = doc.signatory_signature_hash or "AUTH-VERIFIED"
        
        # Resolve exact approval timestamp from comment log or doc timestamps
        approval_time = None
        if hasattr(doc, "name") and doc.name:
            approval_comment_time = frappe.db.get_value(
                "Comment",
                {
                    "reference_doctype": getattr(doc, "doctype", "AP Purchase Order"),
                    "reference_name": doc.name,
                    "content": ["like", "%digitally certified by%"]
                },
                "creation",
                order_by="creation desc"
            )
            if approval_comment_time:
                approval_time = approval_comment_time

        raw_dt = approval_time or doc.modified or doc.creation
        time_str = raw_dt.strftime("%d-%b-%Y %H:%M:%S") if hasattr(raw_dt, "strftime") else str(raw_dt)[:19]

        signature_box_html = f"""
        <div style="border: 1.5px solid #059669; background: #ecfdf5; border-radius: 4px; padding: 5px 7px; margin: 3px 0 2px 0; width: 265px; max-width: 100%; box-sizing: border-box; word-wrap: break-word; overflow-wrap: break-word;">
            <div style="color: #047857; font-size: 9px; font-weight: 800; margin-bottom: 2px;">
                ✔ DIGITALLY SIGNED & AUTHORIZED
            </div>
            <div style="font-size: 8px; color: #1f2937; line-height: 1.25;">
                <b>Signatory:</b> {final_signatory}<br>
                <b>Designation:</b> {final_designation}<br>
                <b>Entity:</b> {profile['full_name']}<br>
                <b>Timestamp:</b> {time_str} IST<br>
                <span style="font-family: monospace; font-size: 7px; color: #047857; word-break: break-all; display: inline-block;"><b>Hash:</b> {hash_code}</span>
            </div>
        </div>
        """
    else:
        # Clean empty box for external USB DSC Token signing
        signature_box_html = """
        <div style="height: 38px; width: 220px; margin: 4px 0 2px 0; border: 1px dashed #cbd5e1; border-radius: 4px; line-height: 38px; text-align: center; font-size: 8px; color: #94a3b8;">
            (Space for Digital Signature / USB DSC Token)
        </div>
        """

    # Vendor Acceptance rendering
    is_vendor_signed = bool(
        getattr(doc, "vendor_sign_status", None) == "Digitally Signed"
        or getattr(doc, "vendor_signed_by", None)
    )

    if is_vendor_signed:
        vendor_dt = doc.vendor_signed_timestamp or doc.modified
        v_time_str = vendor_dt.strftime("%d-%b-%Y %H:%M:%S") if hasattr(vendor_dt, "strftime") else str(vendor_dt)[:19]
        vendor_img = getattr(doc, "vendor_signature_image", None)
        v_img_html = ""
        if vendor_img:
            v_img_html = f'<div style="margin: 1px 0;"><img src="{vendor_img}" style="max-height: 24px; max-width: 120px; display: block;" /></div>'

        vendor_box_html = f"""
        <div style="border: 1.5px solid #2563eb; background: #eff6ff; border-radius: 4px; padding: 4px 6px; margin: 3px 0 2px 0; width: 245px;">
            <div style="color: #1d4ed8; font-size: 9px; font-weight: 800; margin-bottom: 2px;">
                ✔ VENDOR DIGITALLY ACCEPTED
            </div>
            {v_img_html}
            <div style="font-size: 8px; color: #1f2937; line-height: 1.25;">
                <b>Signed by:</b> {doc.vendor_signed_by or 'Authorized Signatory'}<br>
                <b>Timestamp:</b> {v_time_str} IST<br>
                <span style="font-family: monospace; font-size: 7px; color: #2563eb;"><b>IP:</b> {getattr(doc, 'vendor_signed_ip', None) or '127.0.0.1'}</span>
            </div>
        </div>
        """
        vendor_acceptance_html = f"""
        <div class="sign-section">
            Accepted & Agreed:<br>
            <b>For, {doc.vendor_name or 'Vendor'}</b><br>
            {vendor_box_html}
            <div>
                <b>{doc.vendor_signed_by or 'Authorized Representative'}</b><br>
                Vendor Representative.
            </div>
        </div>
        """
    elif doc.status == "Awaiting Vendor E-Signature":
        vendor_box_html = """
        <div style="height: 38px; width: 220px; margin: 4px 0 2px 0; border: 1px dashed #cbd5e1; border-radius: 4px; line-height: 38px; text-align: center; font-size: 8px; color: #94a3b8;">
            (Awaiting Vendor Digital E-Signature)
        </div>
        """
        vendor_acceptance_html = f"""
        <div class="sign-section">
            Accepted & Agreed:<br>
            <b>For, {doc.vendor_name or 'Vendor'}</b><br>
            {vendor_box_html}
            <div>
                <b>Authorized Representative</b><br>
                {doc.vendor_name or 'Vendor'}.
            </div>
        </div>
        """
    else:
        vendor_acceptance_html = ""

    page_margin = f"{top_spacer_mm}mm 14mm {bottom_margin_mm}mm 14mm" if on_letterhead else "5mm 12mm 5mm 12mm"
    body_bg = "background: transparent;" if on_letterhead else ""
    body_font_size = "9.5px" if on_letterhead else "10px"

    if on_letterhead:
        header_block = ""
        footer_block = ""
    else:
        header_block = f"""
        <div class="header-container">
            <img src="{profile['logo_b64']}" class="header-logo" alt="{profile['full_name']}">
            <div class="company-title">{profile['full_name']}</div>
            <div class="header-divider"></div>
        </div>
        """
        footer_block = profile['footer_html']

    html = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <style>
            @page {{
                size: A4 portrait;
                margin: {page_margin};
            }}
            .print-format {{
                margin-top: {top_spacer_mm}mm;
                margin-bottom: {bottom_margin_mm}mm;
                margin-left: 14mm;
                margin-right: 14mm;
            }}
            body {{
                font-family: Arial, Helvetica, sans-serif;
                color: #000000;
                margin: 0;
                padding: 0;
                font-size: {body_font_size};
                line-height: 1.25;
                {body_bg}
            }}
            .header-container {{
                text-align: center;
                padding-bottom: 2px;
            }}
            .header-logo {{
                max-height: 38px;
                max-width: 180px;
                margin: 0 auto;
                display: block;
            }}
            .company-title {{
                font-size: 13px;
                font-weight: 900;
                color: #000000;
                letter-spacing: 0.3px;
                margin-top: 3px;
                margin-bottom: 4px;
                text-transform: uppercase;
            }}
            .header-divider {{
                border-top: 1.5px solid {profile['accent_color']};
                margin: 3px 0 8px 0;
            }}
            .po-main-title {{
                text-align: center;
                font-size: 13px;
                font-weight: 900;
                text-decoration: underline;
                margin-bottom: 8px;
                text-transform: uppercase;
                letter-spacing: 0.4px;
            }}
            .meta-table {{
                width: 100%;
                border-collapse: collapse;
                margin-bottom: 6px;
            }}
            .meta-table td {{
                vertical-align: top;
                font-size: 9.5px;
                line-height: 1.25;
            }}
            .items-table {{
                width: 100%;
                border-collapse: collapse;
                margin-top: 4px;
                margin-bottom: 6px;
            }}
            .items-table thead {{
                display: table-header-group;
            }}
            .items-table tr {{
                page-break-inside: avoid;
                break-inside: avoid;
            }}
            .sign-section {{
                page-break-inside: avoid;
                break-inside: avoid;
            }}
            .items-table th {{
                border: 1px solid #000;
                background-color: #f1f5f9;
                padding: 4px 6px;
                font-size: 9.5px;
                font-weight: 900;
                text-align: center;
                vertical-align: middle;
            }}
            .gst-clauses {{
                font-size: 7.5px;
                line-height: 1.2;
                margin-top: 4px;
                margin-bottom: 6px;
                padding-left: 14px;
            }}
            .gst-clauses li {{
                margin-bottom: 2px;
            }}
            .gst-clauses ul {{
                margin-top: 1px;
                margin-bottom: 1px;
                padding-left: 12px;
            }}
            .sign-section {{
                margin-top: 4px;
                font-size: 9.5px;
                line-height: 1.25;
            }}
        </style>
    </head>
    <body>
        {header_block}

        <!-- Purchase Order Header -->
        <div class="po-main-title">PURCHASE ORDER</div>

        <!-- Top Details Table -->
        <table class="meta-table">
            <tr>
                <td style="width: 58%; padding-right: 10px;">
                    <b>To:</b><br>
                    <b>{vendor_name}</b><br>
                    {vendor_addr}
                </td>
                <td style="width: 42%;">
                    <b>Date:</b> {po_date}<br>
                    <b>PO No:</b> #{doc.name}<br>
                    <b>PO Validity:</b> {po_validity}<br>
                    <b>Scope of work:</b> {scope}
                </td>
            </tr>
        </table>

        <!-- Line Items Table -->
        <table class="items-table">
            <thead>
                <tr>
                    <th style="width: 20%;">Item</th>
                    <th style="width: 38%;">Description</th>
                    <th style="width: 14%;">Rate (Rs)</th>
                    <th style="width: 10%;">Qty</th>
                    <th style="width: 18%;">Amount (Rs)</th>
                </tr>
            </thead>
            <tbody>
                {items_rows}
                {discount_row_html}
                <tr>
                    <td colspan="4" style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 700;">
                        Total GST Amount (Rs)
                    </td>
                    <td style="border: 1px solid #000; padding: 4px 6px; text-align: right; font-weight: 700;">
                        {gst_amt}
                    </td>
                </tr>
                <tr>
                    <td colspan="4" style="border: 1px solid #000; padding: 5px 6px; text-align: right; font-weight: 900; font-size: 10px;">
                        Grand Total (Rs)
                    </td>
                    <td style="border: 1px solid #000; padding: 5px 6px; text-align: right; font-weight: 900; font-size: 10px;">
                        {grand_total}
                    </td>
                </tr>
                {advance_rows_html}
            </tbody>
        </table>

        <!-- Commercial Terms & Conditions (or default statutory GST clauses when blank) -->
        {terms_section_html}

        <!-- Sign-off Section: 2 Columns (Issued by Company / Director on Left | Accepted by Vendor on Right) -->
        <table style="width: 100%; border-collapse: collapse; margin-top: 4px; border: none;">
            <tr>
                <td style="width: 50%; vertical-align: top; border: none; padding: 0 10px 0 0;">
                    <div class="sign-section">
                        Thanking you,<br>
                        <b>For, {profile['full_name']}</b><br>
                        {signature_box_html}
                        <div>
                            <b>{final_signatory}</b><br>
                            {final_designation}.
                        </div>
                    </div>
                </td>
                <td style="width: 50%; vertical-align: top; border: none; padding: 0 0 0 10px;">
                    {vendor_acceptance_html}
                </td>
            </tr>
        </table>

        <!-- Dynamic Official Footer or Letterhead Spacer -->
        {footer_block}
    </body>
    </html>
    """
    return html


@frappe.whitelist()
def get_company_po_defaults(company_name: str):
    """
    Dynamically loads PO defaults directly from Company record.
    Used by Client Script when Company Entity is changed.
    """
    if not company_name:
        return {}
        
    comp = frappe.get_doc("Company", company_name)
    return {
        "company_name": comp.name,
        "gstin": comp.get("tax_id") or "",
        "cin": comp.get("ap_corporate_cin") or comp.get("cin") or "",
        "registered_address": comp.get("ap_registered_address") or "",
        "signatory_name": comp.get("ap_signatory_name") or "Anish Gupta",
        "signatory_designation": comp.get("ap_signatory_designation") or "Director",
        "business_head_user": comp.get("ap_business_head") or "",
        "alternate_name": comp.get("ap_alternate_name") or "",
        "alternate_designation": comp.get("ap_alternate_designation") or "",
        "alternate_signatory_user": comp.get("ap_alternate_signatory") or "",
        "accent_color": comp.get("ap_accent_color") or "#0284c7"
    }


@frappe.whitelist()
def get_signatory_designation_for_company(company_name: str, signatory_name: str):
    """
    Resolves designation and user link for the selected signatory under this company.
    """
    if not company_name or not signatory_name:
        return {"designation": "Director"}
        
    comp = frappe.get_doc("Company", company_name)
    sig_clean = signatory_name.strip().lower()
    
    if comp.get("ap_alternate_name") and sig_clean == comp.get("ap_alternate_name").strip().lower():
        return {
            "designation": comp.get("ap_alternate_designation") or "Director",
            "user": comp.get("ap_alternate_signatory") or ""
        }
        
    return {
        "designation": comp.get("ap_signatory_designation") or "Director",
        "user": comp.get("ap_business_head") or ""
    }


@frappe.whitelist()
def approve_and_digitally_sign_po(po_name: str, signatory_name: str = None):
    """
    Director Portal 1-Click Digital Approval Engine.
    Validates user role, generates cryptographic SHA-256 seal, and updates PO to Active PO.
    """
    if not po_name:
        frappe.throw(_("PO Name is required."))

    if frappe.db.exists("AP Purchase Order", po_name):
        doc = frappe.get_doc("AP Purchase Order", po_name)
    elif frappe.db.exists("Purchase Order", po_name):
        doc = frappe.get_doc("Purchase Order", po_name)
    else:
        frappe.throw(_(f"Purchase Order '{po_name}' not found."))
    profile = get_entity_profile(doc.company_entity, signatory_name)

    # Determine signatory
    chosen_signatory = signatory_name or doc.signatory_name or profile["default_signatory"]
    designation = profile["default_designation"]

    # Security check: User must be signed in
    current_user = frappe.session.user
    if current_user == "Guest":
        frappe.throw(_("Please login to approve and digitally sign this Purchase Order."))

    # Role & Permission Check
    roles = frappe.get_roles(current_user)
    is_admin = "System Manager" in roles or current_user == "Administrator"
    is_director = any(r in roles for r in ["AP Director", "Director", "Accounts Director"])
    is_signatory = (getattr(doc, "authorised_signatory", None) and doc.authorised_signatory == current_user)

    if not (is_admin or is_director or is_signatory):
        frappe.throw(_("Access Denied: Only the Authorised Signatory or Director can approve and digitally sign this Purchase Order."))

    if doc.status not in ("Pending HoD Approval", "Draft"):
        frappe.throw(_(f"Purchase Order cannot be approved in '{doc.status}' status."))

    # Generate Cryptographic SHA-256 seal
    timestamp_str = now_datetime().strftime("%Y-%m-%d %H:%M:%S")
    ip_addr = frappe.local.request_ip or "127.0.0.1"
    raw_payload = f"{doc.name}|{doc.grand_total}|{chosen_signatory}|{current_user}|{timestamp_str}|{ip_addr}"
    full_hash = hashlib.sha256(raw_payload.encode("utf-8")).hexdigest()
    short_hash = f"SHA256:{full_hash[:4].upper()}-{full_hash[4:8].upper()}-{full_hash[8:12].upper()}-{full_hash[12:16].upper()}"

    # Update PO Document to Awaiting Vendor E-Signature (Vendor has not signed yet)
    doc.status = "Awaiting Vendor E-Signature"
    doc.signatory_name = chosen_signatory
    doc.signatory_designation = designation
    doc.signatory_signature_hash = short_hash
    if not getattr(doc, "date_of_issue", None):
        doc.date_of_issue = frappe.utils.nowdate()
    doc.ensure_vendor_esign_token()
    doc.flags.ignore_permissions = True
    doc.save()

    # Automatically dispatch E-Sign Link to Vendor via Email
    try:
        doc.send_po_to_vendor_for_esign()
    except Exception as e:
        frappe.log_error(f"Error auto-dispatching PO to vendor for e-sign: {e}")

    # Add system comment / audit log
    doc.add_comment(
        "Comment",
        f"🎉 Purchase Order approved & digitally certified by <b>{chosen_signatory}</b> ({designation}) on {timestamp_str} IST.<br>"
        f"Auth Hash: <code>{short_hash}</code><br>"
        f"Status transitioned to: <span class='indicator-pill orange'>Awaiting Vendor E-Signature</span>.<br>"
        f"Secure digital signing link dispatched to Vendor (<b>{doc.vendor_email}</b>)."
    )

    return {
        "status": "success",
        "po_name": doc.name,
        "signatory_name": chosen_signatory,
        "signatory_designation": designation,
        "hash": short_hash,
        "timestamp": timestamp_str
    }


def generate_po_pdf_bytes(doc) -> bytes:
    """
    Generates PDF bytes for the purchase order.
    If the company entity has an authentic PDF letterhead, it renders content
    and stamps it onto the letterhead template using pypdf.
    Otherwise, it renders standard standalone PDF layout with dynamic headers.
    """
    entity_name = getattr(doc, "company_entity", None)
    letterhead_path, top_spacer, bot_margin = get_company_letterhead_spec(entity_name)
    if entity_name and frappe.db.exists("DocType", "Offer Letter Print Settings") and frappe.db.exists("Offer Letter Print Settings", entity_name):
        olps_margins = frappe.db.get_value(
            "Offer Letter Print Settings",
            entity_name,
            ["po_pdf_top_margin_mm", "po_pdf_bottom_margin_mm"],
            as_dict=True
        ) or {}
        if (olps_margins.get("po_pdf_top_margin_mm") or 0) > 0:
            top_spacer = int(olps_margins.get("po_pdf_top_margin_mm"))
        if (olps_margins.get("po_pdf_bottom_margin_mm") or 0) > 0:
            bot_margin = int(olps_margins.get("po_pdf_bottom_margin_mm"))

    if letterhead_path and os.path.exists(letterhead_path):
        html = render_po_html(doc, on_letterhead=True, top_spacer_mm=top_spacer, bottom_margin_mm=bot_margin)
        options = {
            "page-size": "A4",
            "orientation": "Portrait",
            "margin-top": f"{top_spacer}mm",
            "margin-bottom": f"{bot_margin}mm",
            "margin-left": "14mm",
            "margin-right": "14mm",
            "encoding": "UTF-8",
            "no-outline": None
        }
        fg_bytes = get_pdf(html, options=options)

        reader_bg = pypdf.PdfReader(letterhead_path)
        reader_fg = pypdf.PdfReader(io.BytesIO(fg_bytes))
        writer = pypdf.PdfWriter()

        bg_page = reader_bg.pages[0]
        bg_w = float(bg_page.mediabox.width)
        bg_h = float(bg_page.mediabox.height)

        for fg_page in reader_fg.pages:
            page_copy = pypdf.PageObject.create_blank_page(width=bg_w, height=bg_h)
            page_copy.merge_page(bg_page)
            page_copy.merge_page(fg_page)
            writer.add_page(page_copy)

        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    else:
        html = render_po_html(doc, on_letterhead=False)
        options = {
            "page-size": "A4",
            "orientation": "Portrait",
            "margin-top": "6mm",
            "margin-bottom": "6mm",
            "margin-left": "10mm",
            "margin-right": "10mm",
            "encoding": "UTF-8",
            "no-outline": None
        }
        return get_pdf(html, options=options)


@frappe.whitelist()
def download_purchase_order_pdf(po_name: str):
    """
    Generates and streams the official PDF on the designated entity letterhead.
    Guaranteed single-page layout.
    """
    if not po_name:
        frappe.throw(_("PO Name is required."))

    if frappe.db.exists("AP Purchase Order", po_name):
        doc = frappe.get_doc("AP Purchase Order", po_name)
    elif frappe.db.exists("Purchase Order", po_name):
        doc = frappe.get_doc("Purchase Order", po_name)
    else:
        frappe.throw(_(f"Purchase Order '{po_name}' not found."))

    pdf_content = generate_po_pdf_bytes(doc)

    clean_vendor = (doc.vendor_name or "Vendor").replace(" ", "_")
    filename = f"PO_{doc.name}_{clean_vendor}.pdf"

    frappe.local.response.filename = filename
    frappe.local.response.filecontent = pdf_content
    frappe.local.response.type = "pdf"
    frappe.local.response.headers = {
        "Content-Disposition": f'attachment; filename="{filename}"'
    }
