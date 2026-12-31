# Copyright (c) 2026, Quanti and contributors
# Enterprise Admin Weekly Vendor Claim Controller (Petty-Cash-Style Multi-Row Architecture)

import io
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import getdate, flt, get_url, now_datetime, cint
from frappe.utils.xlsxutils import make_xlsx
from ap_automation.exceptions import APValidationError, APSecurityError
from ap_automation.services.approval_service import (
    get_applicable_matrix,
    get_current_level_rule,
    validate_approver_identity
)
from ap_automation.services.security import resolve_acting_approver
from ap_automation.services.duplicate_engine import calculate_invoice_fingerprint
from ap_automation.services.notification_service import (
    notify_admin_weekly_submitted,
    notify_admin_weekly_admin_l1_approved,
    notify_admin_weekly_admin_l2_approved,
    notify_admin_weekly_accounts_l1_approved,
    notify_admin_weekly_accounts_l2_approved,
    notify_admin_weekly_paid
)

TDS_SECTION_RATES = {
    "None / Exempt": 0.0,
    "194C - Contractor (1%)": 1.0,
    "194C - Contractor (2%)": 2.0,
    "194C - Company (2%)": 2.0,
    "194J - Technical Fees (2%)": 2.0,
    "194J - Professional/Technical (2%)": 2.0,
    "194J - Professional Fees (10%)": 10.0,
    "194J - Professional (10%)": 10.0,
    "194Q - Purchase of Goods (0.1%)": 0.1,
    "194I - Rent (10%)": 10.0,
    "194I - Rent Land/Building (10%)": 10.0,
    "194I - Rent Plant/Machinery (2%)": 2.0,
    "206AB - Higher Non-Filer (20%)": 20.0,
    "206AB - Non-Filer Higher Rate (20%)": 20.0,
}


class AdminWeeklyVendorClaim(Document):
    """
    Parent Controller for Admin Weekly Vendor Claims.
    Replaces manual weekly Excel spreadsheets with automated multi-row child table intake,
    6-stage AP Approval Matrix workflow:
      Stage 1: Receptionist Submit ->
      Stage 2: Admin L1 Approver (Matrix Level 1) ->
      Stage 3: Admin L2 Approver (Matrix Level 2) ->
      Stage 4: Accounts L1 Auditor (Matrix Level 3) ->
      Stage 5: Accounts L2 Sanction (Matrix Level 4) ->
      Stage 6: Payment Releaser Disburse & UTR Stamp.
    Zero-typing locked bank masters, in-grid bill proof uploaders, statutory GST & TDS sub-ledgers,
    strict identity validation gates, and 1-click Excel export.
    """

    def autoname(self):
        if getattr(self, "name", None):
            return
        from ap_automation.services.naming_service import make_ap_autoname
        self.name = make_ap_autoname(self, "AdminWeekly")

    def validate(self):
        """Standard lifecycle hook called on document save."""
        self.set_claim_metadata()
        self.validate_posting_date()
        self.validate_and_lock_vendor_lines()
        self.validate_role_field_permissions()
        self.calculate_totals()
        self.validate_immutability()

    def set_claim_metadata(self):
        """Generates dynamic voucher title and auto-populates parent company & preparer."""
        if not self.prepared_by:
            self.prepared_by = frappe.session.user if getattr(frappe, "session", None) else "Administrator"

        # Auto-resolve parent company if missing
        if not self.company:
            # 1. From first line item
            if getattr(self, "vendor_lines", None) and len(self.vendor_lines) > 0 and self.vendor_lines[0].company:
                self.company = self.vendor_lines[0].company
            else:
                # 2. From claimant employee record or default
                emp_company = frappe.db.get_value("Employee", {"user_id": self.prepared_by, "status": "Active"}, "company")
                self.company = emp_company or frappe.defaults.get_user_default("Company")

        period_label = self.week_period or "Weekly Claim"
        line_count = len(self.vendor_lines) if getattr(self, "vendor_lines", None) else 0
        self.claim_title = f"Admin Vendor Expenses — {period_label} ({line_count} Bills)"

    def validate_posting_date(self):
        """Blocks future posting dates."""
        if self.posting_date and getdate(self.posting_date) > getdate(frappe.utils.nowdate()):
            frappe.throw(_("Posting Date cannot be set to a future date."), title=_("Invalid Posting Date"), exc=APValidationError)

    def validate_and_lock_vendor_lines(self):
        """
        Validates every line item in the child table grid:
        1. Ensures at least one vendor bill line exists.
        2. Automatically fetches, verifies, and locks Bank Account & IFSC from ERPNext Supplier Master.
        3. Enforces Penny Drop Zero-Trust security checks.
        4. Validates mandatory bill proof and positive amount.
        """
        if not self.vendor_lines or len(self.vendor_lines) == 0:
            frappe.throw(
                _("At least one Vendor Bill line item is required in the table grid before saving."),
                title=_("Empty Table Grid"),
                exc=APValidationError
            )

        is_submitting = getattr(self, "status", "Draft") not in ("Draft", "Rejected")
        seen_bills = {}  # (vendor, inv_no_lower) -> {first_row, idx, slabs: set, total_amt: float, vendor_label, raw_inv_no}

        for idx, row in enumerate(self.vendor_lines, start=1):
            if not row.vendor:
                frappe.throw(_("Row #{0}: Vendor / Supplier is mandatory.").format(idx), title=_("Missing Vendor"), exc=APValidationError)

            if not row.company:
                row.company = self.company or frappe.defaults.get_user_default("Company")
                if not row.company:
                    frappe.throw(_("Row #{0}: Company Entity is mandatory.").format(idx), title=_("Missing Company"), exc=APValidationError)

            val = flt(row.base_amount) or flt(row.amount)
            if val <= 0:
                frappe.throw(_("Row #{0}: Base Taxable Amount must be strictly greater than 0.00.").format(idx), title=_("Invalid Amount"), exc=APValidationError)

            if not getattr(row, "po_type", None):
                row.po_type = "Without PO"

            if row.po_type == "Without PO":
                row.purchase_order = None
                if hasattr(row, "external_po_number"):
                    row.external_po_number = None
                if hasattr(row, "external_po_amount"):
                    row.external_po_amount = 0.0
                if hasattr(row, "external_po_date"):
                    row.external_po_date = None
            elif row.po_type == "With PO":
                if hasattr(row, "external_po_number"):
                    row.external_po_number = None
                if hasattr(row, "external_po_amount"):
                    row.external_po_amount = 0.0
                if hasattr(row, "external_po_date"):
                    row.external_po_date = None
            elif row.po_type == "External / Email PO (Not in System)":
                row.purchase_order = None
                ext_po_no = (getattr(row, "external_po_number", None) or "").strip()
                row.external_po_number = ext_po_no
                ext_po_amt = flt(getattr(row, "external_po_amount", 0.0))

                if is_submitting:
                    if not ext_po_no:
                        frappe.throw(
                            _("Row #{0} ({1}): Manual / Email PO Number is mandatory when PO Type is 'External / Email PO (Not in System)'.").format(
                                idx, row.vendor_name or row.vendor
                            ),
                            title=_("Missing External PO Number"),
                            exc=APValidationError
                        )
                    if ext_po_amt <= 0:
                        frappe.throw(
                            _("Row #{0} ({1}): External PO Value Before GST (INR) must be strictly greater than 0.00.").format(
                                idx, row.vendor_name or row.vendor
                            ),
                            title=_("Missing External PO Value"),
                            exc=APValidationError
                        )
                    if not getattr(row, "po_attachment", None):
                        frappe.throw(
                            _("Row #{0} ({1}): PO / Approval Attachment (External PO / Email copy) is strictly mandatory for External / Email POs.").format(
                                idx, row.vendor_name or row.vendor
                            ),
                            title=_("Missing External PO Copy"),
                            exc=APValidationError
                        )

                if (
                    is_submitting
                    and ext_po_no
                    and ext_po_amt > 0
                    and val > 0
                    and getattr(row, "line_status", "Pending") != "Disputed / Discrepancy"
                ):
                    norm_ext = ext_po_no.lower()
                    prior_admin_invoiced = 0.0
                    if frappe.db.has_column("Admin Vendor Claim Item", "external_po_number"):
                        prior_admin_res = frappe.db.sql(
                            """
                            SELECT SUM(avci.base_amount) as total
                            FROM `tabAdmin Vendor Claim Item` avci
                            JOIN `tabAdmin Weekly Vendor Claim` awvc ON awvc.name = avci.parent
                            WHERE avci.vendor = %s
                              AND LOWER(TRIM(COALESCE(avci.external_po_number, ''))) = %s
                              AND awvc.name != %s
                              AND awvc.docstatus != 2
                              AND awvc.status NOT IN ('Draft', 'Rejected', 'Disputed', 'Cancelled')
                              AND COALESCE(avci.line_status, 'Pending') != 'Disputed / Discrepancy'
                            """,
                            (row.vendor, norm_ext, getattr(self, "name", "NEW") or "NEW"),
                            as_dict=True
                        )
                        prior_admin_invoiced = flt(prior_admin_res[0].total) if prior_admin_res else 0.0

                    prior_vic_invoiced = 0.0
                    if frappe.db.has_column("Vendor Invoice Item", "external_po_number"):
                        has_bpt = frappe.db.has_column("Vendor Invoice Item", "bill_payment_type")
                        bpt_filter = "AND COALESCE(vii.bill_payment_type, 'Final / Regular Bill') != 'Advance / Part Payment'" if has_bpt else ""
                        prior_vic_res = frappe.db.sql(
                            f"""
                            SELECT SUM(vii.base_amount) as total
                            FROM `tabVendor Invoice Item` vii
                            JOIN `tabVendor Invoice Claim` vic ON vic.name = vii.parent
                            WHERE vii.vendor = %s
                              AND LOWER(TRIM(COALESCE(vii.external_po_number, ''))) = %s
                              {bpt_filter}
                              AND vic.docstatus != 2
                              AND vic.status NOT IN ('Draft', 'Rejected', 'Disputed', 'Cancelled')
                            """,
                            (row.vendor, norm_ext),
                            as_dict=True
                        )
                        prior_vic_invoiced = flt(prior_vic_res[0].total) if prior_vic_res else 0.0

                    sibling_ext_sum = sum(
                        flt(r.base_amount) or flt(r.amount)
                        for i, r in enumerate(self.vendor_lines)
                        if i < idx - 1
                        and getattr(r, "vendor", None) == row.vendor
                        and (getattr(r, "external_po_number", None) or "").strip().lower() == norm_ext
                        and getattr(r, "line_status", "Pending") != "Disputed / Discrepancy"
                    )
                    prior_total = round(prior_admin_invoiced + prior_vic_invoiced, 2)
                    cumulative_ext = round(prior_total + sibling_ext_sum + val, 2)
                    allowed_ext_max = round(ext_po_amt * 1.10, 2)  # 10% price tolerance
                    if cumulative_ext > allowed_ext_max:
                        frappe.throw(
                            _(
                                "Row #{0}: External PO Over-Invoicing Detected! Cumulative billed base for External PO '{1}' "
                                "(Prior INR {2:,.2f} + Sibling INR {3:,.2f} + Current INR {4:,.2f} = INR {5:,.2f}) "
                                "exceeds contracted value (INR {6:,.2f} + 10% tolerance = INR {7:,.2f})."
                            ).format(
                                idx, ext_po_no, prior_total, sibling_ext_sum, val, cumulative_ext, ext_po_amt, allowed_ext_max
                            ),
                            title=_("External PO Over-Invoicing Detected"),
                            exc=APValidationError
                        )

            # Auto-inherit Bill Proof & Invoice Date from primary row if this is a Same-Bill GST Split row
            if cint(getattr(row, "is_gst_split_line", 0)) and (row.vendor or "").strip() and (getattr(row, "invoice_number", None) or "").strip():
                _sk = ((row.vendor or "").strip(), (row.invoice_number or "").strip().lower())
                if _sk in seen_bills:
                    _pr = seen_bills[_sk]["first_row"]
                    if not row.receipt_attachment and getattr(_pr, "receipt_attachment", None):
                        row.receipt_attachment = _pr.receipt_attachment
                    if not getattr(row, "invoice_date", None) and getattr(_pr, "invoice_date", None):
                        row.invoice_date = _pr.invoice_date

            if is_submitting and not row.receipt_attachment:
                frappe.throw(
                    _("Row #{0} ({1}): Vendor Bill Proof PDF/Photo attachment is strictly mandatory.").format(idx, row.vendor),
                    title=_("Missing Bill Attachment"),
                    exc=APValidationError
                )

            # Auto-fetch & lock Supplier details and bank account from tabBank Account
            supp = frappe.db.get_value("Supplier", row.vendor, ["supplier_name", "disabled"], as_dict=True)
            if not supp:
                frappe.throw(_("Row #{0}: Supplier '{1}' not found in master.").format(idx, row.vendor), exc=APValidationError)

            if supp.disabled:
                frappe.throw(_("Row #{0}: Supplier '{1}' is Disabled in ERPNext.").format(idx, row.vendor), exc=APSecurityError)

            row.vendor_name = supp.supplier_name

            # Fetch Bank details
            bank_info = self._get_supplier_bank_details(row.vendor)
            if bank_info:
                row.bank_beneficiary_name = bank_info.get("bank_beneficiary_name") or supp.supplier_name
                row.bank_account_number = bank_info.get("bank_account_no") or ""
                row.bank_ifsc_code = bank_info.get("ifsc_code") or ""
                row.penny_drop_status = bank_info.get("penny_drop_status") or "UNVERIFIED"
                # Auto-fill from Bank Master only if available; preserve manual attachment uploaded on the row
                fetched_proof = bank_info.get("bank_proof_attachment") or ""
                if fetched_proof or not getattr(row, "bank_proof_attachment", None):
                    row.bank_proof_attachment = fetched_proof or getattr(row, "bank_proof_attachment", "") or ""

                if is_submitting and bank_info.get("penny_drop_status") == "LOCKED_PENNY_DROP_MISMATCH":
                    frappe.throw(
                        _("Row #{0} ({1}): Bank account is hard-locked due to NPCI Penny Drop Name Mismatch! "
                          "Submission is halted until Accounts Manager override.").format(idx, row.vendor),
                        title=_("Penny Drop Security Lockout"),
                        exc=APSecurityError
                    )
            elif is_submitting:
                row.bank_beneficiary_name = row.bank_beneficiary_name or supp.supplier_name

            # 1. Intra-Voucher Duplicate Invoice Protection (with Same-Bill Multi-GST Split support)
            vendor_key = (row.vendor or "").strip()
            inv_no = (getattr(row, "invoice_number", None) or "").strip().lower()
            if vendor_key and inv_no:
                bill_tuple = (vendor_key, inv_no)
                is_split = cint(getattr(row, "is_gst_split_line", 0))
                _row_amt_cur = flt(row.total_invoice_amount) or flt(row.amount) or val
                slab_key = (
                    str(getattr(row, "gst_rate", "") or "").strip(),
                    str(getattr(row, "tax_type", "") or "").strip(),
                    round(flt(val), 2),
                )
                if bill_tuple in seen_bills:
                    entry = seen_bills[bill_tuple]
                    if not is_split:
                        frappe.throw(
                            _("Row #{0}: Duplicate Invoice detected! Invoice '{1}' for Vendor '{2}' is entered multiple times in this claim. "
                              "If this is the same bill split across different GST rates, tick 'Same Bill (GST Split)' or click '+ Split GST Row'.").format(
                                idx, row.invoice_number, row.vendor_name or row.vendor
                            ),
                            title=_("Duplicate Line Item in Claim"),
                            exc=APValidationError
                        )
                    parent_row = entry["first_row"]
                    if not getattr(row, "invoice_date", None) and getattr(parent_row, "invoice_date", None):
                        row.invoice_date = parent_row.invoice_date
                    if not getattr(row, "receipt_attachment", None) and getattr(parent_row, "receipt_attachment", None):
                        row.receipt_attachment = parent_row.receipt_attachment
                    if getattr(row, "invoice_date", None) and getattr(parent_row, "invoice_date", None):
                        if str(row.invoice_date) != str(parent_row.invoice_date):
                            frappe.throw(
                                _("Row #{0}: Same-Bill GST Split row for Invoice '{1}' must have the same Invoice Date ({2}) as Row #{3}.").format(
                                    idx, row.invoice_number, parent_row.invoice_date, entry["idx"]
                                ),
                                title=_("GST Split Invoice Date Mismatch"),
                                exc=APValidationError
                            )
                    if slab_key in entry["slabs"]:
                        frappe.throw(
                            _("Row #{0}: Duplicate GST Split Line! Invoice '{1}' already has a row with the exact same GST rate ({2}), Tax Type ({3}), and Base Amount (INR {4:,.2f}).").format(
                                idx, row.invoice_number, slab_key[0], slab_key[1], slab_key[2]
                            ),
                            title=_("Duplicate GST Split Line"),
                            exc=APValidationError
                        )
                    entry["slabs"].add(slab_key)
                    entry["total_amt"] = round(entry["total_amt"] + _row_amt_cur, 2)
                else:
                    seen_bills[bill_tuple] = {
                        "first_row": row,
                        "idx": idx,
                        "slabs": {slab_key},
                        "total_amt": round(_row_amt_cur, 2),
                        "vendor_label": row.vendor_name or row.vendor,
                        "raw_inv_no": row.invoice_number,
                    }

                # 2. Group-Wide Cross-Lane Duplicate Spend Detection (AP Spend Fingerprint)
                row_amt = flt(row.total_invoice_amount) or flt(row.amount) or val
                if row_amt > 0:
                    inv_hash = calculate_invoice_fingerprint(row.vendor_name or row.vendor, row.invoice_number, row_amt)
                    collisions = frappe.get_all(
                        "AP Spend Fingerprint",
                        filters={
                            "fingerprint_hash": inv_hash,
                            "tier": "EXACT_INVOICE",
                            "status": "ACTIVE"
                        },
                        fields=["document_type", "document_name", "company", "invoice_number", "amount"],
                        limit=1
                    )
                    for c in collisions:
                        if c["document_name"] == self.name:
                            continue
                        frappe.throw(
                            _("Row #{0}: Cross-Lane Duplicate Spend Detected! Invoice '{1}' from '{2}' "
                              "(Amount: ₹{3:,.2f}) has already been claimed in {4} #{5} under Company '{6}'. "
                              "Duplicate submissions across spend lanes are strictly blocked.").format(
                                idx, row.invoice_number, row.vendor_name or row.vendor, row_amt, c["document_type"], c["document_name"], c["company"]
                            ),
                            title=_("Cross-Lane Duplicate Spend Detected"),
                            exc=APValidationError
                        )

    def validate_role_field_permissions(self):
        """
        Enforces strict RBAC:
        Admin/Reception can only enter vendor, invoice details, proof, and base amount.
        Only Accounts L1 and Accounts L2 can modify GST rates, TDS sections, or adjust financial amounts.
        """
        if self.is_new():
            return

        old_doc = self.get_doc_before_save()
        if not old_doc:
            return

        # Allow Receptionist/Maker to freely fix GST, Tax Type, and TDS while still in Draft or Returned to Reception', 'Returned', 'Returned for Correction
        editable_statuses = ('Draft', 'Returned to Reception', 'Returned', 'Returned for Correction')
        if self.status in editable_statuses and old_doc.status in editable_statuses:
            return

        user = frappe.session.user if getattr(frappe, "session", None) else "Administrator"
        roles = frappe.get_roles(user) if user else []
        is_accounts_authorized = any(r in roles for r in ["Accounts User", "Accounts Manager", "Accounts L1 Auditor", "Accounts Director", "AP Director", "System Manager", "Administrator"])

        if not is_accounts_authorized:
            old_rows = {r.name: r for r in (old_doc.vendor_lines or [])}
            for row in (self.vendor_lines or []):
                if row.name and row.name in old_rows:
                    old_r = old_rows[row.name]
                    # Disallow altering GST or TDS by non-accounts users
                    if old_r.gst_rate and row.gst_rate and old_r.gst_rate != row.gst_rate:
                        frappe.throw(
                            _("Unauthorized: Only Accounts L1 and Accounts L2 are authorized to modify GST classification."),
                            title=_("Permission Denied"),
                            exc=APSecurityError
                        )
                    if hasattr(old_r, "tax_type") and hasattr(row, "tax_type") and old_r.tax_type and row.tax_type and old_r.tax_type != row.tax_type:
                        frappe.throw(
                            _("Unauthorized: Only Accounts L1 and Accounts L2 are authorized to modify Tax Type classification."),
                            title=_("Permission Denied"),
                            exc=APSecurityError
                        )
                    if old_r.tds_section and row.tds_section and old_r.tds_section != row.tds_section:
                        frappe.throw(
                            _("Unauthorized: Only Accounts L1 and Accounts L2 are authorized to classify TDS sections."),
                            title=_("Permission Denied"),
                            exc=APSecurityError
                        )

    @staticmethod
    def _get_supplier_bank_details(supplier_id):
        """Queries the active Bank Account linked to the Supplier with approval enforcement."""
        has_pd = frappe.db.has_column("Bank Account", "penny_drop_status")
        pd_select = ", ba.penny_drop_status" if has_pd else ""
        has_bp = frappe.db.has_column("Bank Account", "bank_proof_attachment")
        bp_select = ", ba.bank_proof_attachment" if has_bp else ""
        has_status = frappe.db.has_column("Bank Account", "approval_status")
        status_filter = "AND (ba.approval_status = 'Approved / Active' OR ba.approval_status IS NULL OR ba.approval_status = '')" if has_status else ""

        accs = frappe.db.sql(
            f"""
            SELECT ba.name, ba.bank, ba.bank_account_no, ba.branch_code, ba.account_name{pd_select}{bp_select}
            FROM `tabBank Account` ba
            WHERE ba.party_type = 'Supplier' AND ba.party = %s {status_filter}
            ORDER BY ba.is_default DESC, ba.creation DESC
            LIMIT 1
            """,
            (supplier_id,),
            as_dict=True
        )
        if accs:
            bp_url = accs[0].get("bank_proof_attachment") or ""
            if not bp_url:
                bp_url = frappe.db.get_value(
                    "File",
                    {"attached_to_doctype": "Bank Account", "attached_to_name": accs[0].name},
                    "file_url",
                    order_by="creation desc"
                ) or ""
            if not bp_url and frappe.db.has_column("Supplier", "bank_proof_attachment"):
                bp_url = frappe.db.get_value("Supplier", supplier_id, "bank_proof_attachment") or ""
            return {
                "bank_name": accs[0].bank or "",
                "bank_account_no": accs[0].bank_account_no or "",
                "ifsc_code": accs[0].branch_code or "",
                "penny_drop_status": accs[0].get("penny_drop_status") or "VERIFIED",
                "bank_beneficiary_name": accs[0].account_name or "",
                "bank_proof_attachment": bp_url
            }
        return None

    def calculate_totals(self):
        """Auto-computes row-level GST, TDS, Net Pay and voucher-level totals."""
        tot_base = 0.0
        tot_gst = 0.0
        tot_tds = 0.0
        tot_net = 0.0

        for row in (self.vendor_lines or []):
            base = flt(row.base_amount)
            if base <= 0 and flt(row.amount) > 0:
                base = flt(row.amount)
                row.base_amount = base

            # GST computation
            rate_str = row.gst_rate or "18%"
            gst_pct = flt(str(rate_str).replace("%", "").strip() or 0.0)
            gst_amt = round(base * (gst_pct / 100.0), 2)
            total_bill = round(base + gst_amt, 2)

            # GST vs IGST split (Automated 50:50 CGST & SGST Split vs Inter-State IGST)
            tax_type = getattr(row, "tax_type", "Intra-State (CGST + SGST)") or "Intra-State (CGST + SGST)"
            if "Inter-State" in tax_type or "IGST" in tax_type:
                row.tax_type = "Inter-State (IGST)"
                row.igst_amount = gst_amt
                row.cgst_amount = 0.0
                row.sgst_amount = 0.0
            else:
                row.tax_type = "Intra-State (CGST + SGST)"
                half_gst = round(gst_amt / 2.0, 2)
                row.cgst_amount = half_gst
                row.sgst_amount = round(gst_amt - half_gst, 2)
                row.igst_amount = 0.0

            # Statutory Indian TDS Withholding computation (1961 & 2025 Act)
            section = row.tds_section or "None / Exempt"
            try:
                from ap_automation.services.tds_service import calculate_tds
                tds_info = calculate_tds(base, section)
                tds_rate = tds_info.get("rate", 0.0)
                tds_amt = tds_info.get("tds_amount", 0.0)
            except Exception:
                tds_rate = TDS_SECTION_RATES.get(section)
                if tds_rate is None:
                    import re
                    m = re.search(r"\((\d+(?:\.\d+)?)\s*%\)", section)
                    tds_rate = flt(m.group(1)) if m else flt(row.tds_rate)
                tds_amt = round(base * (tds_rate / 100.0), 2)

            adv_amt = flt(getattr(row, "advance_amount", 0.0) or 0.0)
            adj_amt = flt(getattr(row, "adjustment_amount", 0.0) or 0.0)
            net_pay = round(max(total_bill - tds_amt - adv_amt - adj_amt, 0.0), 2)

            row.gst_amount = gst_amt
            row.total_invoice_amount = total_bill
            row.tds_rate = tds_rate
            row.tds_amount = tds_amt
            row.amount = net_pay

            # If line is disputed / flagged as discrepancy, exclude from payable net totals
            if getattr(row, "line_status", "Pending") == "Disputed / Discrepancy":
                continue

            tot_base += base
            tot_gst += gst_amt
            tot_tds += tds_amt
            tot_net += net_pay

        self.total_lines = len(self.vendor_lines) if self.vendor_lines else 0
        v_names = sorted({(getattr(r, "vendor_name", None) or getattr(r, "vendor", None) or "").strip() for r in (self.vendor_lines or []) if (getattr(r, "vendor_name", None) or getattr(r, "vendor", None))})
        self.vendors_summary = ", ".join(v_names)[:140]
        self.total_base_amount = round(tot_base, 2)
        self.total_gst_amount = round(tot_gst, 2)
        self.total_tds_amount = round(tot_tds, 2)
        self.total_amount = round(tot_net, 2)

    def validate_immutability(self):
        """Prevents tampering once approved beyond Draft."""
        if self.is_new():
            return
        old_status = frappe.db.get_value(self.doctype, self.name, "status")
        if old_status in ("Pending Accounts L2 Approval", "Queued for Payment Release", "Approved for Payment", "Queued in Batch", "Paid") and self.status == old_status:
            old_count = frappe.db.count("Admin Vendor Claim Item", {"parent": self.name})
            if old_count != len(self.vendor_lines):
                frappe.throw(_("Immutability Violation: Approved weekly vouchers cannot be modified."), exc=APSecurityError)

    def before_delete(self):
        """Hard-blocks deletion of approved or in-process weekly vendor claims."""
        if getattr(self, "status", "Draft") not in ("Draft", "Rejected"):
            raise APSecurityError(
                f"Cannot delete Admin Weekly Vendor Claim '{self.name}' in status '{self.status}'. "
                "Only Draft or Rejected vouchers can be deleted."
            )

    def on_cancel(self):
        """Releases spend fingerprints if claim is cancelled."""
        self._release_line_spend_fingerprints()

    def _register_line_spend_fingerprints(self):
        """Registers active line items (and combined multi-GST invoice totals) in AP Spend Fingerprint ledger."""
        combined = {}
        for row in (self.vendor_lines or []):
            vendor = (row.vendor_name or row.vendor or "").strip()
            inv = (getattr(row, "invoice_number", None) or "").strip()
            amt = flt(row.total_invoice_amount) or flt(row.amount) or flt(row.base_amount)
            if vendor and inv and amt > 0:
                key = (vendor, inv.lower())
                if key not in combined:
                    combined[key] = {"vendor": vendor, "inv": inv, "amt": 0.0, "company": row.company or self.company}
                combined[key]["amt"] = round(combined[key]["amt"] + amt, 2)
        for _k, info in combined.items():
            inv_hash = calculate_invoice_fingerprint(info["vendor"], info["inv"], info["amt"])
            if not frappe.db.exists("AP Spend Fingerprint", {"fingerprint_hash": inv_hash, "tier": "EXACT_INVOICE", "status": "ACTIVE"}):
                frappe.get_doc({
                    "doctype": "AP Spend Fingerprint",
                    "fingerprint_hash": inv_hash,
                    "tier": "EXACT_INVOICE",
                    "company": info["company"],
                    "document_type": self.doctype,
                    "document_name": self.name,
                    "payee_name": info["vendor"],
                    "invoice_number": info["inv"],
                    "amount": info["amt"],
                    "status": "ACTIVE"
                }).insert(ignore_permissions=True)

    def _release_line_spend_fingerprints(self):
        """Releases line fingerprints if rejected or returned to Draft."""
        frappe.db.sql(
            "UPDATE `tabAP Spend Fingerprint` SET status = 'RELEASED' WHERE document_name = %s AND document_type = %s",
            (self.name, self.doctype)
        )

    def _settle_line_spend_fingerprints(self):
        """Marks line fingerprints as settled upon bank disbursement."""
        frappe.db.sql(
            "UPDATE `tabAP Spend Fingerprint` SET status = 'SETTLED' WHERE document_name = %s AND document_type = %s",
            (self.name, self.doctype)
        )


# --------------------------------------------------------------------------------------
# WHITELISTED LIFECYCLE WORKFLOW TRANSITION APIS (AP APPROVAL MATRIX ROUTED)
# --------------------------------------------------------------------------------------

@frappe.whitelist()
def supplier_query(doctype, txt, searchfield, start, page_len, filters):
    """Returns suppliers matching search text, allowing claimants to pick active vendors without needing Purchase User role."""
    search_txt = f"%{txt}%"
    return frappe.db.sql(
        """
        SELECT name, supplier_name
        FROM `tabSupplier`
        WHERE disabled = 0
          AND (name LIKE %s OR supplier_name LIKE %s)
        ORDER BY
          CASE WHEN name LIKE %s THEN 0 ELSE 1 END,
          name ASC
        LIMIT %s OFFSET %s
        """,
        (search_txt, search_txt, f"{txt}%", int(page_len or 20), int(start or 0))
    )


@frappe.whitelist()
def get_supplier_bank_info(supplier):
    """Fetches legal name and verified bank account details for a Supplier."""
    supp = frappe.db.get_value("Supplier", supplier, ["supplier_name", "disabled"], as_dict=True)
    if not supp:
        return None

    bank_info = AdminWeeklyVendorClaim._get_supplier_bank_details(supplier) or {}
    return {
        "supplier_name": supp.supplier_name,
        "disabled": supp.disabled,
        "bank_name": bank_info.get("bank_name", ""),
        "bank_account_number": bank_info.get("bank_account_no", ""),
        "bank_ifsc_code": bank_info.get("ifsc_code", ""),
        "penny_drop_status": bank_info.get("penny_drop_status", "UNVERIFIED"),
        "bank_beneficiary_name": bank_info.get("bank_beneficiary_name", supp.supplier_name),
        "bank_proof_attachment": bank_info.get("bank_proof_attachment", "")
    }


@frappe.whitelist()
def get_external_po_history(vendor, external_po_number, current_claim=None):
    """
    Returns prior billed summary and latest PO metadata (amount, date, attachment)
    for a given (vendor, external_po_number) across both Admin Weekly Vendor Claim
    and Vendor Invoice Claim (case-insensitive).
    """
    vendor = (vendor or "").strip()
    ext_po_no = (external_po_number or "").strip()
    if not vendor or not ext_po_no:
        return None

    norm_ext = ext_po_no.lower()
    exclude_claim = (current_claim or "NEW").strip()

    prior_admin_billed = 0.0
    latest_meta = {}

    if frappe.db.has_column("Admin Vendor Claim Item", "external_po_number"):
        admin_rows = frappe.db.sql(
            """
            SELECT avci.base_amount, avci.external_po_amount, avci.external_po_date,
                   avci.po_attachment, awvc.name as claim_name, awvc.status
            FROM `tabAdmin Vendor Claim Item` avci
            JOIN `tabAdmin Weekly Vendor Claim` awvc ON awvc.name = avci.parent
            WHERE avci.vendor = %s
              AND LOWER(TRIM(COALESCE(avci.external_po_number, ''))) = %s
              AND awvc.name != %s
              AND awvc.docstatus != 2
              AND awvc.status NOT IN ('Rejected', 'Disputed', 'Cancelled')
              AND COALESCE(avci.line_status, 'Pending') != 'Disputed / Discrepancy'
            ORDER BY awvc.modified DESC
            """,
            (vendor, norm_ext, exclude_claim),
            as_dict=True
        )
        for r in admin_rows:
            if r.status != "Draft":
                prior_admin_billed += flt(r.base_amount)
            if not latest_meta and (flt(r.external_po_amount) > 0 or r.external_po_date or r.po_attachment):
                latest_meta = {
                    "external_po_amount": flt(r.external_po_amount),
                    "external_po_date": str(r.external_po_date) if r.external_po_date else "",
                    "po_attachment": r.po_attachment or "",
                    "source_claim": r.claim_name
                }

    prior_vic_billed = 0.0
    if frappe.db.has_column("Vendor Invoice Item", "external_po_number"):
        has_bpt = frappe.db.has_column("Vendor Invoice Item", "bill_payment_type")
        bpt_select = ", COALESCE(vii.bill_payment_type, 'Final / Regular Bill') as bill_payment_type" if has_bpt else ""
        vic_rows = frappe.db.sql(
            f"""
            SELECT vii.base_amount, vii.external_po_amount, vii.external_po_date,
                   vii.po_attachment, vic.name as claim_name, vic.status{bpt_select}
            FROM `tabVendor Invoice Item` vii
            JOIN `tabVendor Invoice Claim` vic ON vic.name = vii.parent
            WHERE vii.vendor = %s
              AND LOWER(TRIM(COALESCE(vii.external_po_number, ''))) = %s
              AND vic.docstatus != 2
              AND vic.status NOT IN ('Rejected', 'Disputed', 'Cancelled')
            ORDER BY vic.modified DESC
            """,
            (vendor, norm_ext),
            as_dict=True
        )
        for r in vic_rows:
            if r.status != "Draft" and r.get("bill_payment_type", "Final / Regular Bill") != "Advance / Part Payment":
                prior_vic_billed += flt(r.base_amount)
            if not latest_meta and (flt(r.external_po_amount) > 0 or r.external_po_date or r.po_attachment):
                latest_meta = {
                    "external_po_amount": flt(r.external_po_amount),
                    "external_po_date": str(r.external_po_date) if r.external_po_date else "",
                    "po_attachment": r.po_attachment or "",
                    "source_claim": r.claim_name
                }

    total_prior_billed = round(prior_admin_billed + prior_vic_billed, 2)
    po_amt = flt(latest_meta.get("external_po_amount", 0.0))
    remaining = round(max(0.0, po_amt - total_prior_billed), 2) if po_amt > 0 else 0.0

    return {
        "external_po_number": ext_po_no,
        "external_po_amount": po_amt,
        "external_po_date": latest_meta.get("external_po_date", ""),
        "po_attachment": latest_meta.get("po_attachment", ""),
        "prior_billed": total_prior_billed,
        "remaining_balance": remaining,
        "found_prior": bool(latest_meta or total_prior_billed > 0)
    }


def _resolve_matrix_level_approver(doc, level_number: int):
    """
    Finds designated approver rule from AP Approval Matrix for lane 'Admin Weekly Vendor Claim'.
    Provides safe role-based fallbacks if matrix is not yet configured for this company.
    """
    matrix = get_applicable_matrix("Admin Weekly Vendor Claim", doc.company, doc.total_amount)
    if not matrix:
        matrix = get_applicable_matrix("AP Vendor Invoice", doc.company, doc.total_amount)

    if matrix:
        rule = get_current_level_rule(matrix, level_number)
        if rule and getattr(rule, "designated_approver", None):
            return rule

    # Fallback to role-based approver resolution if matrix rule is not defined
    fallback_roles_map = {
        1: ["Admin L1 Approver", "Admin Manager"],
        2: ["Admin L2 Approver", "Admin Manager", "AP Director"],
        3: ["Accounts L1 Auditor", "Accounts User"],
        4: ["Accounts Director", "AP Director", "Accounts Manager"]
    }
    roles = fallback_roles_map.get(level_number, ["Admin L1 Approver"])
    from ap_automation.services.notification_service import _get_matrix_or_role_approvers
    approvers = _get_matrix_or_role_approvers(
        company=doc.company,
        document_lane="Admin Weekly Vendor Claim",
        level_number=level_number,
        fallback_roles=roles
    )
    fallback_user = approvers[0] if approvers else (getattr(doc, "owner", None) or "Administrator")

    class FallbackRule:
        def __init__(self, user):
            self.designated_approver = user
            self.allow_delegation = 1

    return FallbackRule(fallback_user)


@frappe.whitelist()
def submit_to_admin_l1(docname):
    """
    Stage 1 -> Stage 2: Receptionist submits to Admin L1.
    Resolves Level 1 designated approver from AP Matrix and sends 1-to-1 forward email.
    """
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    valid_submit_statuses = (
        "Draft", "Not Saved", "Rejected", "Returned to Reception", "Returned to Custodian",
        "Returned", "Disputed", "Returned for Correction"
    )
    if doc.status not in valid_submit_statuses and not (doc.status and str(doc.status).startswith("Returned")):
        frappe.throw(_("Voucher must be in Draft or Returned status to submit."))

    # Resolve Level 1 designated approver
    rule_1 = _resolve_matrix_level_approver(doc, level_number=1)

    doc.status = "Pending Admin L1"
    doc.current_approval_level = 1
    doc.designated_approver = rule_1.designated_approver
    doc.admin_rejection_reason = ""
    doc.save(ignore_permissions=True)

    # Register line spend fingerprints in AP Spend Fingerprint ledger
    doc._register_line_spend_fingerprints()

    doc.add_comment("Comment", text=f"🚀 <b>Submitted to Admin L1:</b> Forwarded to designated approver <b>{doc.designated_approver}</b>.")

    # 1-to-1 forward email
    notify_admin_weekly_submitted(doc.name)

    return {
        "status": doc.status,
        "designated_approver": doc.designated_approver,
        "message": _("Voucher successfully submitted to Admin L1 ({0}).").format(doc.designated_approver)
    }


@frappe.whitelist()
def approve_admin_l1(docname):
    """
    Stage 2 -> Stage 3: Admin L1 Approver sign-off.
    Enforces strict user identity validation.
    Resolves Level 2 designated approver from AP Matrix and sends 1-to-1 forward email.
    """
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    if doc.status != "Pending Admin L1":
        frappe.throw(_("Voucher must be in 'Pending Admin L1' status."))

    # Strict Identity Gate
    validate_approver_identity(doc.designated_approver, frappe.session.user, allow_delegation=True)

    # Resolve Level 2 designated approver
    rule_2 = _resolve_matrix_level_approver(doc, level_number=2)

    doc.admin_l1_approver = frappe.session.user
    doc.admin_l1_date = now_datetime()
    doc.status = "Pending Admin L2"
    doc.current_approval_level = 2
    doc.designated_approver = rule_2.designated_approver
    doc.save(ignore_permissions=True)

    doc.add_comment("Comment", text=f"✅ <b>Admin L1 Approved:</b> Approved by {frappe.session.user}. Forwarded to Admin L2 <b>{doc.designated_approver}</b>.")

    # 1-to-1 forward email
    notify_admin_weekly_admin_l1_approved(doc.name)

    return {
        "status": doc.status,
        "designated_approver": doc.designated_approver,
        "message": _("Admin L1 Review approved. Forwarded to Admin L2 ({0}).").format(doc.designated_approver)
    }


@frappe.whitelist()
def approve_admin_l2(docname):
    """
    Stage 3 -> Stage 4: Admin L2 Head sign-off.
    Enforces strict user identity validation.
    Resolves Level 3 (Accounts L1 Auditor) from AP Matrix and sends 1-to-1 forward email.
    """
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    if doc.status != "Pending Admin L2":
        frappe.throw(_("Voucher must be in 'Pending Admin L2' status."))

    # Strict Identity Gate
    validate_approver_identity(doc.designated_approver, frappe.session.user, allow_delegation=True)

    # Resolve Level 3 designated approver (Accounts L1 Auditor)
    rule_3 = _resolve_matrix_level_approver(doc, level_number=3)

    doc.admin_l2_approver = frappe.session.user
    doc.admin_l2_date = now_datetime()
    doc.status = "Pending Accounts L1 Review"
    doc.current_approval_level = 3
    doc.designated_approver = rule_3.designated_approver
    doc.save(ignore_permissions=True)

    doc.add_comment("Comment", text=f"✅ <b>Admin L2 Sign-Off:</b> Approved by {frappe.session.user}. Transferred to Accounts L1 Audit <b>{doc.designated_approver}</b>.")

    # 1-to-1 forward email
    notify_admin_weekly_admin_l2_approved(doc.name)

    return {
        "status": doc.status,
        "designated_approver": doc.designated_approver,
        "message": _("Admin L2 Sign-off complete. Transferred to Accounts L1 Review ({0}).").format(doc.designated_approver)
    }


@frappe.whitelist()
def approve_accounts_l1(docname):
    """
    Stage 4 -> Stage 5: Accounts L1 Audit clearance.
    Verifies GST rates, TDS deductions, invoice attachments, and vendor bank verification.
    Resolves Level 4 (Accounts L2 / Director) from AP Matrix and sends 1-to-1 forward email.
    """
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    if doc.status not in ("Pending Accounts L1 Review", "Pending Accounts Review"):
        frappe.throw(_("Voucher must be in 'Pending Accounts L1 Review' status."))

    # Strict Identity Gate
    validate_approver_identity(doc.designated_approver, frappe.session.user, allow_delegation=True)

    # Resolve Level 4 designated approver (Accounts L2 / Director Sanction)
    rule_4 = _resolve_matrix_level_approver(doc, level_number=4)

    doc.accounts_l1_approver = frappe.session.user
    doc.accounts_l1_date = now_datetime()
    # Backward compatibility fields
    doc.accounts_reviewer = frappe.session.user
    doc.accounts_date = now_datetime()

    doc.status = "Pending Accounts L2 Approval"
    doc.current_approval_level = 4
    doc.designated_approver = rule_4.designated_approver
    doc.save(ignore_permissions=True)

    doc.add_comment("Comment", text=f"🔍 <b>Accounts L1 Audit Cleared:</b> Tax & compliance verified by {frappe.session.user}. Awaiting Accounts L2 Sanction <b>{doc.designated_approver}</b>.")

    # 1-to-1 forward email
    notify_admin_weekly_accounts_l1_approved(doc.name)

    return {
        "status": doc.status,
        "designated_approver": doc.designated_approver,
        "message": _("Accounts L1 Audit cleared. Transferred to Accounts L2 Sanction ({0}).").format(doc.designated_approver)
    }

# Backward compatible alias
approve_accounts = approve_accounts_l1


@frappe.whitelist()
def approve_accounts_l2(docname):
    """
    Stage 5 -> Stage 6: Accounts L2 / Director authorization.
    Enforces strict user identity validation.
    Queues voucher in Payment Batch for Bank Release.
    """
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    if doc.status not in ("Pending Accounts L2 Approval", "Approved for Payment"):
        frappe.throw(_("Voucher must be in 'Pending Accounts L2 Approval' to sanction."))

    # Strict Identity Gate
    validate_approver_identity(doc.designated_approver, frappe.session.user, allow_delegation=True)

    doc.accounts_l2_approver = frappe.session.user
    doc.accounts_l2_date = now_datetime()
    # Backward compatibility fields
    doc.director_approver = frappe.session.user
    doc.director_date = now_datetime()

    doc.status = "Queued for Payment Release"
    doc.current_approval_level = 5
    doc.designated_approver = ""
    doc.batch_id = f"BATCH-ADMIN-{doc.name[-5:]}"
    doc.save(ignore_permissions=True)

    doc.add_comment("Comment", text=f"⭐ <b>Accounts L2 Sanction Approved:</b> Payout sanctioned by {frappe.session.user}. Queued in payment batch **{doc.batch_id}**.")

    # Notification email to Submitter + Payment Releasers
    notify_admin_weekly_accounts_l2_approved(doc.name)

    return {
        "status": doc.status,
        "batch_id": doc.batch_id,
        "message": _("Accounts L2 Payout sanctioned. Queued in Payment Batch for Bank Release.")
    }

# Backward compatible alias
sanction_director = approve_accounts_l2


@frappe.whitelist()
def disburse_payment(docname, utr_number=None):
    """
    Stage 6: Settlement stamped with Bank UTR by Payment Releaser.
    """
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    if doc.status not in ("Queued for Payment Release", "Queued in Batch", "Approved for Payment"):
        frappe.throw(_("Voucher must be in 'Queued for Payment Release' to disburse."))

    user = frappe.session.user
    roles = frappe.get_roles(user) if user else []
    if not any(r in roles for r in ["Payment Releaser", "Accounts Manager", "Accounts Director", "System Manager", "Administrator"]):
        frappe.throw(_("Unauthorized: Only users with 'Payment Releaser' role can disburse payments."), exc=APSecurityError)

    utr = utr_number or f"BANK{now_datetime().strftime('%Y%m%d%H%M%S')}"

    doc.disbursement_utr = utr
    doc.payment_releaser = user
    doc.disbursement_date = now_datetime()
    doc.status = "Paid"
    doc.current_approval_level = 6
    doc.designated_approver = ""
    doc.save(ignore_permissions=True)

    # Permanently settle fingerprints in ledger
    doc._settle_line_spend_fingerprints()

    doc.add_comment("Comment", text=f"💳 <b>Disbursed & Paid via Bank:</b> UTR Reference #{utr} by {user}.")

    # Notification email to Submitter + Accounts
    notify_admin_weekly_paid(doc.name, utr)

    return {"status": doc.status, "utr": utr, "message": _("All line payouts settled. Stamped with Bank UTR #{0}.").format(utr)}


@frappe.whitelist()
def reject_or_return(docname, reason_code, remarks, return_to="Draft", line_rejections=None):
    """
    Enhanced Targeted Rejection & Return Hook:
    1. Supports returning to Reception (Draft), Admin L1, Admin L2, or Accounts L1.
    2. Records per-line rejection status & comments when line_rejections are supplied.
    3. Remembers return_origin_stage and re-assigns designated_approver.
    4. Sends threaded notification email.
    """
    import json as _json
    if not remarks or len(remarks.strip()) < 10:
        frappe.throw(_("Detailed remarks are strictly mandatory for rejection (minimum 10 characters)."), title=_("Remarks Required"))

    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    user = frappe.session.user
    now_str = now_datetime().strftime("%Y-%m-%d %H:%M:%S")

    parsed_lines = _json.loads(line_rejections) if isinstance(line_rejections, str) else (line_rejections or [])
    line_notes_summary = []
    if isinstance(parsed_lines, list) and parsed_lines:
        row_by_name = {r.name: r for r in (doc.vendor_lines or [])}
        row_by_idx = {cint(r.idx): r for r in (doc.vendor_lines or [])}
        for lr in parsed_lines:
            target = row_by_name.get(lr.get("name")) or row_by_idx.get(cint(lr.get("idx")))
            if not target:
                continue
            l_comment = (lr.get("comment") or lr.get("discrepancy_remarks") or "").strip() or remarks.strip()
            target.line_status = "Disputed / Discrepancy"
            target.discrepancy_remarks = l_comment
            line_notes_summary.append(
                f"Row #{target.idx} ({target.vendor_name or target.vendor} - Inv {target.invoice_number or 'N/A'}): {l_comment}"
            )

    full_remarks = remarks.strip()
    if line_notes_summary:
        full_remarks = full_remarks + "\nLine-Item Comments:\n- " + "\n- ".join(line_notes_summary)

    origin_stage = doc.status
    rej_text = f"[{now_str}] Returned from {origin_stage} by {user} | Reason: {reason_code} | Notes: {full_remarks}"
    doc.admin_rejection_reason = rej_text
    doc.return_to = return_to
    doc.return_origin_stage = origin_stage

    # Update level and designated approver based on target return stage
    if return_to == "Draft":
        doc.status = "Draft"
        doc.current_approval_level = 0
        doc.designated_approver = doc.prepared_by
        doc._release_line_spend_fingerprints()
    elif return_to == "Pending Admin L1":
        doc.status = "Pending Admin L1"
        doc.current_approval_level = 1
        rule_1 = _resolve_matrix_level_approver(doc, 1)
        doc.designated_approver = rule_1.designated_approver
    elif return_to == "Pending Admin L2":
        doc.status = "Pending Admin L2"
        doc.current_approval_level = 2
        rule_2 = _resolve_matrix_level_approver(doc, 2)
        doc.designated_approver = rule_2.designated_approver
    elif return_to in ("Pending Accounts L1 Review", "Pending Accounts Review"):
        doc.status = "Pending Accounts L1 Review"
        doc.current_approval_level = 3
        rule_3 = _resolve_matrix_level_approver(doc, 3)
        doc.designated_approver = rule_3.designated_approver
    else:
        doc.status = "Draft"
        doc.current_approval_level = 0
        doc.designated_approver = doc.prepared_by

    doc.save(ignore_permissions=True)

    frappe.log_error(title=f"Admin Vendor Claim Returned: {docname}", message=rej_text)
    doc.add_comment("Comment", text=f"🚫 <b>Voucher Returned to {doc.status}:</b> {reason_code} — {remarks.strip()} (Origin: {origin_stage})")

    # Send targeted email notification
    send_rejection_email_thread(doc, origin_stage, doc.status, reason_code, remarks)

    return {"status": doc.status, "message": _("Voucher returned to {0}.").format(doc.status), "rejection_log": rej_text}


@frappe.whitelist()
def resubmit_corrected_voucher(docname, remarks=None):
    """
    Fast-Track Resubmission API:
    When Reception or Admin corrects the discrepancy, they resubmit directly back
    to the stage that returned it (e.g. back to Accounts L1 or Accounts L2), bypassing
    already-approved stages. Re-assigns designated_approver from matrix.
    """
    if not docname:
        frappe.throw(_("Document name is required."))

    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    target = doc.return_origin_stage or "Pending Accounts L1 Review"
    user = frappe.session.user

    # Resolve target level and approver
    if target in ("Pending Accounts L1 Review", "Pending Accounts Review"):
        target_status = "Pending Accounts L1 Review"
        lvl = 3
    elif target in ("Pending Accounts L2 Approval", "Approved for Payment"):
        target_status = "Pending Accounts L2 Approval"
        lvl = 4
    elif target == "Pending Admin L2":
        target_status = "Pending Admin L2"
        lvl = 2
    else:
        target_status = "Pending Admin L1"
        lvl = 1

    rule = _resolve_matrix_level_approver(doc, lvl)

    doc.status = target_status
    doc.current_approval_level = lvl
    doc.designated_approver = rule.designated_approver
    doc.return_origin_stage = None
    doc.admin_rejection_reason = ""
    doc.save(ignore_permissions=True)

    doc.add_comment("Comment", text=f"🚀 <b>Corrected & Resubmitted:</b> Resubmitted by {user}. Fast-tracked directly to **{target_status}** ({doc.designated_approver}).")

    # Send targeted email update
    send_resubmission_email_thread(doc, target_status, user, remarks)

    return {
        "status": doc.status,
        "designated_approver": doc.designated_approver,
        "message": _("Voucher successfully resubmitted directly to {0} ({1}).").format(target_status, doc.designated_approver)
    }


def send_rejection_email_thread(doc, origin_stage, return_to, reason_code, remarks):
    """Sends a targeted notification email to the recipient of the return."""
    try:
        recipients = []
        if return_to == "Draft" and doc.prepared_by:
            recipients.append(doc.prepared_by)
        elif doc.designated_approver:
            recipients.append(doc.designated_approver)

        recipients = [r for r in recipients if r and "@" in r]
        if not recipients:
            return

        subject = f"[AP-ADMIN-VOUCHER] Weekly Vendor Claim #{doc.name} — Action Required: Discrepancy Returned"
        doc_url = get_url(f"/desk/admin-weekly-vendor-claim/{doc.name}")

        message = f"""
        <div style="font-family: Arial, sans-serif; line-height: 1.6; color: #1e293b;">
            <h3 style="color: #dc2626;">🚫 Weekly Vendor Voucher Returned for Discrepancy</h3>
            <p>Admin Weekly Vendor Claim <b>#{doc.name}</b> (<i>{doc.week_period or 'Weekly Claim'}</i>) has been returned from <b>{origin_stage}</b> to <b>{return_to}</b>.</p>
            <div style="background: #fef2f2; border-left: 4px solid #ef4444; padding: 12px; margin: 15px 0;">
                <p style="margin: 0; font-weight: bold; color: #991b1b;">Reason Code: {reason_code}</p>
                <p style="margin: 6px 0 0 0; color: #7f1d1d;">Reviewer Notes: {remarks}</p>
            </div>
            <p>Please review and correct the affected vendor line item(s). Once corrected, click <b>Resubmit Corrected Voucher</b> on the document to fast-track it directly back to {origin_stage}.</p>
            <p><a href="{doc_url}" style="background: #2563eb; color: #ffffff; padding: 8px 16px; text-decoration: none; border-radius: 4px; font-weight: bold; display: inline-block;">Open Voucher #{doc.name}</a></p>
        </div>
        """

        frappe.sendmail(
            recipients=list(set(recipients)),
            subject=subject,
            message=message,
            reference_doctype=doc.doctype,
            reference_name=doc.name
        )
    except Exception as e:
        frappe.log_error(title=f"Failed to send rejection email: {doc.name}", message=str(e))


def send_resubmission_email_thread(doc, target, resubmitter, remarks):
    """Sends email notification on fast-track resubmission strictly to designated approver."""
    try:
        recipients = []
        if doc.designated_approver and "@" in doc.designated_approver:
            recipients.append(doc.designated_approver)

        if not recipients:
            return

        subject = f"[AP-ADMIN-VOUCHER] Weekly Vendor Claim #{doc.name} — Resubmitted for {target}"
        doc_url = get_url(f"/desk/admin-weekly-vendor-claim/{doc.name}")

        message = f"""
        <div style="font-family: Arial, sans-serif; line-height: 1.6; color: #1e293b;">
            <h3 style="color: #059669;">🚀 Corrected Weekly Vendor Voucher Resubmitted</h3>
            <p>Admin Weekly Vendor Claim <b>#{doc.name}</b> has been corrected and resubmitted by <b>{resubmitter}</b> directly to you for <b>{target}</b>.</p>
            <p>Remarks: {remarks or 'Discrepancies corrected.'}</p>
            <p><a href="{doc_url}" style="background: #059669; color: #ffffff; padding: 8px 16px; text-decoration: none; border-radius: 4px; font-weight: bold; display: inline-block;">Review Voucher #{doc.name}</a></p>
        </div>
        """

        frappe.sendmail(
            recipients=list(set(recipients)),
            subject=subject,
            message=message,
            reference_doctype=doc.doctype,
            reference_name=doc.name
        )
    except Exception as e:
        frappe.log_error(title=f"Failed to send resubmission email: {doc.name}", message=str(e))


@frappe.whitelist()
def generate_weekly_excel_download(docname):
    """
    Generates exact Excel Spreadsheet matching the Admin team's format,
    including the statutory GST, TDS, and Net Pay sub-ledger,
    and injecting clean =HYPERLINK(..., 'View Proof') formulas in the Proof PDF column.
    """
    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)

    headers = [
        "Sr.No",
        "Vendor Category",
        "Supplier / Vendor",
        "Vendor Legal Name",
        "Company",
        "Invoice #",
        "Invoice Date",
        "PO Type",
        "Purchase Order",
        "PO / Approval Proof",
        "Base Taxable (INR)",
        "GST %",
        "Calculated GST (INR)",
        "Total Bill (INR)",
        "TDS Section",
        "Deducted TDS (INR)",
        "Net Pay (INR)",
        "Proof PDF",
        "Name As Per Bank Records",
        "Bank Ac No",
        "IFSC Code",
        "Remarks"
    ]

    rows = []
    for idx, row in enumerate(doc.vendor_lines, start=1):
        proof_formula = ""
        if row.receipt_attachment:
            full_url = get_url(row.receipt_attachment)
            proof_formula = f'=HYPERLINK("{full_url}", "View Proof")'

        po_proof_formula = ""
        if getattr(row, "po_attachment", None):
            full_po_url = get_url(row.po_attachment)
            po_proof_formula = f'=HYPERLINK("{full_po_url}", "View PO / Approval")'

        po_ref_display = row.purchase_order or ""
        if (row.po_type or "") == "External / Email PO (Not in System)":
            ext_no = (getattr(row, "external_po_number", None) or "").strip()
            po_ref_display = f"EXT: {ext_no}" if ext_no else "EXT: (Not Specified)"

        rows.append([
            idx,
            row.vendor_category or "",
            row.vendor or "",
            row.vendor_name or "",
            row.company or doc.company or "",
            row.invoice_number or "",
            str(row.invoice_date or ""),
            row.po_type or "Without PO",
            po_ref_display,
            po_proof_formula,
            flt(row.base_amount),
            row.gst_rate or "18%",
            flt(row.gst_amount),
            flt(row.total_invoice_amount),
            row.tds_section or "None / Exempt",
            flt(row.tds_amount),
            flt(row.amount),
            proof_formula,
            row.bank_beneficiary_name or row.vendor_name or "",
            f"'{row.bank_account_number}" if row.bank_account_number else "",
            row.bank_ifsc_code or "",
            row.remarks or ""
        ])

    # Grand Total row
    rows.append([
        "",
        "TOTAL",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        "",
        flt(doc.total_base_amount),
        "",
        flt(doc.total_gst_amount),
        round(flt(doc.total_base_amount) + flt(doc.total_gst_amount), 2),
        "",
        flt(doc.total_tds_amount),
        flt(doc.total_amount),
        "",
        "",
        "",
        "",
        f"Total Bills: {doc.total_lines or len(doc.vendor_lines)}"
    ])

    xlsx_file = make_xlsx([headers] + rows, "Admin Weekly Vendor Claims")

    frappe.response["filename"] = f"Admin_Weekly_Vendor_Claim_{doc.name}.xlsx"
    frappe.response["filecontent"] = xlsx_file.getvalue()
    frappe.response["type"] = "binary"



@frappe.whitelist()
def trigger_payment_release_notification(docname: str):
    """
    Maker-Checker Handoff:
    Invoked by the Maker (Accounts) after uploading the Admin Weekly Vendor disbursal file to the IDFC Portal.
    Dynamically resolves the designated AP Director (TO) and Accounts Director (CC) strictly from the AP Approval Matrix,
    stamps immutable audit logs, updates payment release flags, and sends official notification email with direct voucher link.
    """
    if not docname:
        frappe.throw(_("Document Name is required."))

    doc = frappe.get_doc("Admin Weekly Vendor Claim", docname)
    user = frappe.session.user

    allowed_roles = {
        "Accounts Director", "Accounts L2 / Director Approver", "Accounts Auditor", "Accounts L1 Approver",
        "Accounts User", "Accounts Manager", "Admin L2 Approver", "Payment Releaser", "AP Director",
        "AP Director", "System Manager", "Administrator"
    }
    user_roles = set(frappe.get_roles(user))
    if not (allowed_roles & user_roles) and user != "Administrator":
        frappe.throw(_("You do not have permission to trigger payment release notifications."))

    if doc.status not in ("Queued for Payment Release", "Queued in Batch", "Approved for Payment", "Paid"):
        frappe.throw(_("Voucher {0} must be in 'Queued for Payment Release' to trigger payment release.").format(docname))

    from ap_automation.services.notification_service import notify_payment_releaser_on_idfc_upload

    res = notify_payment_releaser_on_idfc_upload(
        voucher_doctype=doc.doctype,
        voucher_name=doc.name,
        uploaded_by=user
    )

    releaser = res.get("releaser")
    ad = res.get("accounts_director")

    doc.db_set({
        "payment_release_notified": 1,
        "payment_release_notified_on": now_datetime(),
        "payment_release_maker": user,
        "payment_releaser": releaser if releaser and not doc.payment_releaser else doc.payment_releaser
    }, update_modified=False)

    releaser_display = frappe.db.get_value("User", releaser, "full_name") or releaser
    ad_display = (frappe.db.get_value("User", ad, "full_name") or ad) if ad else "N/A"
    doc.add_comment(
        "Comment",
        text=f"📤 <b>Payment Release Notified:</b> IDFC Excel disbursal file uploaded to IDFC Netbanking by {user}. "
             f"Payout authorization request dispatched to AP Director (<b>{releaser_display}</b>) with CC to Accounts Director (<b>{ad_display}</b>)."
    )
    frappe.db.commit()

    return {
        "status": "SUCCESS",
        "docname": doc.name,
        "releaser": releaser,
        "accounts_director": ad,
        "message": _("Payment Release notification sent! AP Director ({0}) has been notified.").format(releaser_display)
    }
