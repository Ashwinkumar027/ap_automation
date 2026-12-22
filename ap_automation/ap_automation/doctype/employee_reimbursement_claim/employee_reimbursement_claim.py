# Copyright (c) 2026, Quanti and contributors
# For license information, please see license.txt

"""
Enterprise Employee Business Expense & Reimbursement Claim Controller
Inherits from APDocument base controller.
Enforces:
1. Dynamic HRMS Profile & Reporting Manager Binding (Zero-typing, O(1) indexed lookup).
2. Category-Specific Validation Rules for all 5 Enterprise Categories:
   - Category 1: Client Visit (Mandatory Pre-Travel Approval reference OR Email Approval Screenshot).
   - Category 2: Team Lunch / Outing (Participant headcount validation + budget tracking).
   - Category 3: Dinner Allowance (Late-night dinner allowance validation).
   - Category 4: Branch Expense & Maintenance (Housekeeping, repairs, facility maintenance).
   - Category 5: General Expense (Itemized receipts & statutory B2B GSTIN checks).
3. Universal Multi-Tier Fast-Track Rerouting Support.
4. Mandatory Bill Proofs on all reimbursement lines.
5. Group-Wide Cross-Lane & Cross-Company Duplicate Spend Fingerprint Engine (O(1) SHA-256).
6. Segregation of Duties and Self-Approval Prevention.
"""

import re
from typing import Dict, Any, List, Optional
import frappe
from frappe.utils import flt, getdate, nowdate, cstr
from ap_automation.controllers.ap_document import APDocument
from ap_automation.exceptions import APValidationError, APSecurityError
from ap_automation.services import hrms_hierarchy_service
from ap_automation.services.duplicate_engine import (
    calculate_invoice_fingerprint,
    register_spend_fingerprint,
    release_spend_fingerprint
)
from ap_automation.services import reimbursement_policy_service
from ap_automation.services import employee_reimbursement_permission_service

GSTIN_REGEX = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$")


class EmployeeReimbursementClaim(APDocument):
    """
    Unified 5-Category Employee Reimbursement Claim Controller.
    """

    def autoname(self):
        if getattr(self, "name", None):
            return
        from ap_automation.services.naming_service import make_ap_autoname
        self.name = make_ap_autoname(self, "Reimb", include_employee=True)

    def before_validate(self):
        """Clean up empty child rows before mandatory and validation checks."""
        cat = getattr(self, "claim_category", "") or "General Expense"
        if cat == "Client Visit Travel":
            if getattr(self, "expense_lines", None):
                self.expense_lines = [
                    r for r in self.expense_lines
                    if (flt(getattr(r, "amount", 0)) > 0 or getattr(r, "receipt_attachment", None))
                ]
        else:
            if getattr(self, "expense_lines", None):
                self.expense_lines = [
                    r for r in self.expense_lines
                    if (flt(getattr(r, "amount", 0)) > 0 or getattr(r, "receipt_attachment", None) or getattr(r, "merchant_name", None) or getattr(r, "invoice_number", None) or (getattr(r, "description", None) and str(r.description).strip()))
                ]

        if getattr(self, "client_visit_legs", None):
            self.client_visit_legs = [
                r for r in self.client_visit_legs
                if (getattr(r, "client_name", None) or getattr(r, "from_location", None) or getattr(r, "to_location", None) or flt(getattr(r, "distance_km", 0)) > 0 or flt(getattr(r, "leg_amount", 0)) > 0)
            ]

    def _is_draft_or_returned(self) -> bool:
        st = getattr(self, "status", "Draft") or "Draft"
        return st in (
            "Draft", "Not Saved", "Returned to Employee", "Returned for Correction",
            "Disputed", "Pending Employee Resubmission", "Rejected", "Returned"
        ) or str(st).startswith("Returned")

    def validate(self):
        """Lifecycle hook executed on document save."""
        self.bind_and_lock_hrms_profile()
        self.validate_salary_bank_account()
        self.validate_category_and_pre_approvals()

        # Sanitize payment_mode_used against Select options
        valid_modes = {"GPAY / UPI", "Company Credit Card", "Personal Credit Card", "Cash", "Bank Transfer"}
        for row in getattr(self, "expense_lines", []):
            if hasattr(row, "payment_mode_used") and row.payment_mode_used and row.payment_mode_used not in valid_modes:
                row.payment_mode_used = "GPAY / UPI"
        if hasattr(self, "payment_mode_used") and self.payment_mode_used and self.payment_mode_used not in valid_modes:
            self.payment_mode_used = "GPAY / UPI"

        self.validate_expense_lines()
        self.calculate_settlement_totals()
        self.auto_link_and_unlock_receipt_files()
        self.validate_jv_number_permissions()

        # Map base fields for APDocument fingerprint and corporate batch release
        self.payee_name = getattr(self, "employee_name", "") or getattr(self, "employee", "")
        self.bank_account_number = getattr(self, "bank_account_number", "")
        self.bank_ifsc_code = getattr(self, "bank_ifsc_code", "")
        self.total_amount = self.net_payable_amount

    def before_save(self):
        """Enforces immutability on in-flight and approved documents."""
        if self.is_new():
            return

        old_doc = self.get_doc_before_save()
        if not old_doc:
            return

        # If document is in intermediate workflow or approved/paid status
        old_status = getattr(old_doc, "status", None) or "Draft"
        returned_editable_statuses = (
            "Draft", "Not Saved", "Returned to Employee", "Returned for Correction",
            "Disputed", "Pending Employee Resubmission", "Cancelled", "Rejected", "Returned"
        )
        if (
            old_status not in returned_editable_statuses
            and not str(old_status).startswith("Returned")
        ):
            # Check if this is a regular UI save (status unchanged)
            if getattr(old_doc, "status", None) == self.status and not getattr(self.flags, "in_workflow_transition", False):
                self._check_tamper_attempt(old_doc)

    def _check_tamper_attempt(self, old_doc=None):
        """Prevents unauthorized modification of lines, amounts, and metadata while in workflow."""
        if not old_doc:
            old_doc = self.get_doc_before_save()
        if not old_doc:
            return

        # Dynamic Role Permission Engine Check
        user = frappe.session.user
        user_roles = set(frappe.get_roles(user)) if user else set()

        reviewer_roles = {
            "Receptionist",
            "Admin L1 Approver",
            "Admin L2 Approver",
            "Admin Manager",
            "Accounts L1 Auditor",
            "Accounts User",
            "Accounts Manager",
            "Accounts Director",
            "System Manager",
            "Administrator"
        }
        has_reviewer_role = bool(user_roles.intersection(reviewer_roles)) or user in ("Administrator", "administrator@example.com")
        has_write_perm = frappe.has_permission(self.doctype, "write", self)

        if has_reviewer_role or has_write_perm:
            # Authorized reviewer editing - allow line, head, amount, and classification adjustments
            old_lines = getattr(old_doc, "expense_lines", []) or []
            new_lines = getattr(self, "expense_lines", []) or []

            changes = []
            if len(old_lines) != len(new_lines):
                changes.append(f"Line count changed from {len(old_lines)} to {len(new_lines)}")

            for idx, (o_row, n_row) in enumerate(zip(old_lines, new_lines), 1):
                for fld in ("expense_head", "expense_type", "amount", "merchant_name", "receipt_attachment", "payment_proof_attachment", "additional_proof_attachment", "description", "invoice_number"):
                    o_v = getattr(o_row, fld, None)
                    n_v = getattr(n_row, fld, None)
                    if o_v != n_v:
                        changes.append(f"Row {idx} {fld}: '{o_v}' -> '{n_v}'")

            if changes:
                role_label = ", ".join(user_roles.intersection(reviewer_roles)) or "Authorized Reviewer"
                trail_note = f"Reviewer edit by {user} ({role_label}): " + "; ".join(changes[:5])
                if len(changes) > 5:
                    trail_note += f" (+{len(changes) - 5} more)"
                self.add_comment("Edit", trail_note)

            self.calculate_settlement_totals()
            return

        # 1. Critical Header Fields Guard (for standard employee / non-reviewers)
        critical_fields = [
            "total_claim_amount",
            "net_payable_amount",
            "total_amount",
            "employee",
            "claim_category",
            "company",
            "bank_account_number",
            "bank_ifsc_code",
            "pre_travel_request",
            "pre_approval_attachment"
        ]
        for field in critical_fields:
            old_val = getattr(old_doc, field, None)
            new_val = getattr(self, field, None)
            if old_val and new_val and old_val != new_val:
                raise APSecurityError(
                    f"Tamper Alert: Field '{field}' cannot be modified because document '{self.name}' "
                    f"is locked in workflow status '{self.status}'. Any changes require an official Rejection / Return."
                )

        # 2. Child Table Lines Guard
        old_lines = getattr(old_doc, "expense_lines", []) or []
        new_lines = getattr(self, "expense_lines", []) or []
        if len(old_lines) != len(new_lines):
            raise APSecurityError(
                f"Tamper Alert: Cannot add or remove expense lines on document '{self.name}' "
                f"in status '{self.status}'."
            )

        for idx, (o_row, n_row) in enumerate(zip(old_lines, new_lines), 1):
            for lf in ("amount", "merchant_name", "receipt_attachment", "payment_proof_attachment", "additional_proof_attachment", "invoice_number", "expense_date"):
                if getattr(o_row, lf, None) != getattr(n_row, lf, None):
                    # Allow attachment updates by Receptionist when returned for receipt correction
                    if lf in ("receipt_attachment", "payment_proof_attachment", "additional_proof_attachment") and self.status == "Pending Receptionist" and getattr(self, "is_resubmission", 0) == 1:
                        continue
                    raise APSecurityError(
                        f"Tamper Alert: Row {idx} ({lf}) cannot be modified on document '{self.name}' "
                        f"in status '{self.status}'."
                    )

    def on_update(self):
        """Auto-syncs edited claim amounts into any linked open Weekly Accounts Audit Batch."""
        self._sync_open_weekly_audit_batches()

    def _sync_open_weekly_audit_batches(self):
        """Keeps open Weekly Accounts Audit Batch rows & header totals in sync whenever this claim is edited."""
        if not getattr(self, "name", None):
            return
        try:
            linked = frappe.db.sql(
                """
                SELECT it.name AS item_name, it.parent AS batch_name
                FROM `tabWeekly Accounts Audit Item` it
                JOIN `tabWeekly Accounts Audit Batch` b ON b.name = it.parent
                WHERE it.voucher_no = %s
                  AND IFNULL(b.status, '') NOT IN ('Paid', 'Closed', 'Cancelled')
                """,
                (self.name,),
                as_dict=True,
            )
            if not linked:
                return

            new_claimed = round(flt(self.total_claim_amount), 2)
            new_sanc = round(flt(self.net_payable_amount if self.net_payable_amount is not None else self.sanctioned_amount), 2)
            affected_batches = set()

            for row in linked:
                frappe.db.set_value(
                    "Weekly Accounts Audit Item",
                    row.item_name,
                    {
                        "claimed_amount": new_claimed,
                        "sanctioned_amount": new_sanc,
                    },
                    update_modified=False,
                )
                affected_batches.add(row.batch_name)

            excluded_statuses = ("Disputed / Returned", "Returned to Employee", "Returned to Receptionist")
            for batch_name in affected_batches:
                all_items = frappe.get_all(
                    "Weekly Accounts Audit Item",
                    filters={"parent": batch_name},
                    fields=["claimed_amount", "sanctioned_amount", "status"],
                )
                tot_claimed = round(sum(flt(r.claimed_amount) for r in all_items), 2)
                tot_sanc = round(
                    sum(
                        flt(r.sanctioned_amount if r.sanctioned_amount is not None else r.claimed_amount)
                        for r in all_items
                        if r.status not in excluded_statuses
                    ),
                    2,
                )
                frappe.db.set_value(
                    "Weekly Accounts Audit Batch",
                    batch_name,
                    {
                        "total_claimed_amount": tot_claimed,
                        "total_sanctioned_amount": tot_sanc,
                    },
                    update_modified=False,
                )
        except Exception as e:
            frappe.log_error(f"Weekly batch auto-sync warning for {self.name}: {e}", "Weekly Batch Auto-Sync")

    def before_submit(self):
        """Pre-submission verification."""
        self.validate_category_and_pre_approvals()

    def on_submit(self):
        """Registers line-level spend fingerprints upon submission."""
        super().on_submit()
        self._register_line_spend_fingerprints()
        self._mark_linked_pre_travel_claimed()

    def on_cancel(self):
        """Releases line-level spend fingerprints if claim is cancelled."""
        super().on_cancel()
        self._release_line_spend_fingerprints()
        self._unmark_linked_pre_travel_claimed()

    def bind_and_lock_hrms_profile(self):
        """Pulls and binds employee profile and reporting manager directly from HRMS."""
        emp_id = getattr(self, "employee", None)
        if not emp_id:
            emp_rec = frappe.db.get_value("Employee", {"user_id": frappe.session.user}, "name")
            if emp_rec:
                self.employee = emp_rec
                emp_id = emp_rec
            else:
                raise APValidationError("Employee ID is mandatory to file a reimbursement claim.")

        emp_profile = hrms_hierarchy_service.get_employee_hrms_profile(emp_id)

        # Enforce employee filing authorization (Self or Subordinate only for non-global users, or Receptionist proxy filing for Dinner Allowance)
        user = frappe.session.user
        user_roles = set(frappe.get_roles(user)) if user else set()
        is_receptionist_proxy = (
            ("Receptionist" in user_roles or "System Manager" in user_roles or user in ("Administrator", "administrator@example.com"))
            and getattr(self, "claim_category", "") == "Dinner Allowance"
        )
        if is_receptionist_proxy:
            self.is_proxy_claim = 1
            if not getattr(self, "proxy_claimant", None):
                self.proxy_claimant = user
        elif not employee_reimbursement_permission_service.is_global_view_user(user):
            allowed_emps = employee_reimbursement_permission_service.get_subordinate_employees_for_user(user)
            if not allowed_emps:
                own_emp = frappe.db.get_value("Employee", {"user_id": user}, "name")
                if own_emp:
                    allowed_emps = [own_emp]
            if allowed_emps and emp_id not in allowed_emps:
                raise APSecurityError(
                    f"Security Violation: You are not authorized to create or edit reimbursement claims for Employee '{emp_id}'."
                )

        if getattr(self, "company", None) and self.company != emp_profile["company"] and frappe.session.user != "Administrator" and not is_receptionist_proxy:
            raise APSecurityError(
                f"Security Violation: You cannot file a claim under '{self.company}'. "
                f"Your profile is locked to HRMS entity '{emp_profile['company']}'."
            )

        self.company = emp_profile["company"]
        self.employee_name = emp_profile["employee_name"]
        self.department = emp_profile["department"]

        # Resolve bank details from HRMS employee profile for Drafts; preserve locked bank details once submitted
        if getattr(self, "status", "Draft") in ("Draft", "Not Saved", "Returned to Employee") or not getattr(self, "bank_account_number", None):
            bank_ac = emp_profile.get("bank_ac_no") or getattr(self, "bank_account_number", None)
            ifsc = hrms_hierarchy_service.resolve_employee_ifsc(
                emp_profile.get("custom_ifsc_code"),
                emp_profile.get("ifsc_code"),
                getattr(self, "bank_ifsc_code", None),
            )
            b_name = emp_profile.get("bank_name") or getattr(self, "bank_name", None)

            if not bank_ac or not ifsc:
                emp_meta = frappe.get_meta("Employee")
                proj = ["bank_ac_no", "bank_name", "ifsc_code"]
                if emp_meta and emp_meta.has_field("custom_ifsc_code"):
                    proj.append("custom_ifsc_code")
                emp_db = frappe.db.get_value("Employee", emp_id, proj, as_dict=True) or {}
                bank_ac = bank_ac or emp_db.get("bank_ac_no")
                ifsc = hrms_hierarchy_service.resolve_employee_ifsc(
                    ifsc,
                    emp_db.get("custom_ifsc_code"),
                    emp_db.get("ifsc_code"),
                )
                b_name = b_name or emp_db.get("bank_name")

            self.bank_account_number = bank_ac or ""
            self.bank_name = b_name or ""
            self.bank_ifsc_code = ifsc or ""

        # Resolve and bind Reporting Manager
        try:
            mgr_info = hrms_hierarchy_service.get_reporting_manager_for_employee(emp_id)
            self.reporting_manager = mgr_info.get("manager_employee_id")
            self.manager_user_id = mgr_info.get("manager_user_id")
        except Exception as e:
            is_submitting = getattr(self, "docstatus", 0) == 1 or not self._is_draft_or_returned()
            if is_submitting:
                raise
            self.reporting_manager = None
            self.manager_user_id = None


    def validate_jv_number_permissions(self):
        """Enforces that only Accounts L1 Auditor, Accounts Director, or System Manager can set or update JV Number and JV Date."""
        if self.is_new() and not getattr(self, "jv_number", None) and not getattr(self, "jv_date", None):
            return

        # Check if jv_number or jv_date is being modified or set
        if not self.is_new():
            old_vals = frappe.db.get_value("Employee Reimbursement Claim", self.name, ["jv_number", "jv_date"], as_dict=True) or {}
            old_jv = old_vals.get("jv_number")
            old_date = str(old_vals.get("jv_date") or "")
            cur_date = str(self.jv_date or "")
            if old_jv == self.jv_number and old_date == cur_date:
                return
        elif not getattr(self, "jv_number", None) and not getattr(self, "jv_date", None):
            return

        # 1. Enforce workflow stage: JV can only be assigned once the claim reaches Queued in Admin Batch, Admin review, or Accounts stage
        disallowed_stages = ("Draft", "Pending Manager", "Pending Receptionist", "Rejected")
        if (getattr(self, "jv_number", None) or getattr(self, "jv_date", None)) and self.status in disallowed_stages:
            msg = f"JV Number and Date can only be assigned once the voucher reaches Admin/Accounts review (current status: '{self.status}')."
            frappe.log_error(f"Premature JV Assignment on {self.name}: {msg}", "Reimbursement Validation")
            raise APValidationError(msg)

        # 2. Strict Role Enforcement: Only Accounts L1 Auditor, Accounts Director, or System Manager
        user = frappe.session.user
        if user in ("Administrator", "administrator@example.com"):
            return

        user_roles = frappe.get_roles(user)
        allowed_roles = ["Accounts L1 Auditor", "Accounts Director", "System Manager"]
        if not any(r in user_roles for r in allowed_roles):
            msg = (
                f"Unauthorized: User '{user}' is not authorized to edit JV Number or JV Date. "
                f"Only Accounts L1 Auditor, Accounts Director, or System Manager can assign or modify JV details."
            )
            frappe.log_error(f"Unauthorized JV Edit on {self.name}: {msg}", "Reimbursement Authorization")
            raise APValidationError(msg)

    def validate_salary_bank_account(self):
        """Ensures verified salary bank account exists in HRMS before allowing submission."""
        if (not getattr(self, "bank_account_number", None) or not getattr(self, "bank_ifsc_code", None)) and getattr(self, "employee", None):
            emp_bank = frappe.db.get_value(
                "Employee",
                self.employee,
                ["bank_name", "bank_ac_no", "ifsc_code", "custom_ifsc_code"],
                as_dict=True,
            )
            if emp_bank:
                if not getattr(self, "bank_name", None) and emp_bank.get("bank_name"):
                    self.bank_name = emp_bank.get("bank_name")
                if not getattr(self, "bank_account_number", None) and emp_bank.get("bank_ac_no"):
                    self.bank_account_number = emp_bank.get("bank_ac_no")
                resolved_ifsc = emp_bank.get("ifsc_code") or emp_bank.get("custom_ifsc_code")
                if not getattr(self, "bank_ifsc_code", None) and resolved_ifsc:
                    self.bank_ifsc_code = resolved_ifsc

        if not getattr(self, "bank_account_number", None) or not getattr(self, "bank_ifsc_code", None):
            raise APValidationError(
                "Banking Details Missing: Your salary bank account or IFSC code is not configured in HRMS. "
                "Please contact HR to update your bank master before submitting claims."
            )

    def validate_category_and_pre_approvals(self):
        """
        Validates category specific business rules:
        - Client Visit: Requires either an Approved Pre-Travel Request OR Pre-Approval Screenshot Attachment.
        - Team Lunch: Validates participants and headcount cap.
        - Dinner Allowance: Late night allowance rules.
        """
        cat = getattr(self, "claim_category", "") or getattr(self, "expense_type", "") or "General Expense"
        is_submitting = getattr(self, "docstatus", 0) == 1 or not self._is_draft_or_returned()

        # Normalize category naming
        if cat in ("Client Visit", "Client Visit Travel"):
            self.claim_category = "Client Visit Travel"
            # PRE-APPROVAL VALIDATION FOR CLIENT VISIT
            ptr_name = getattr(self, "pre_travel_request", None)
            attachment = getattr(self, "pre_approval_attachment", None)

            if is_submitting:
                if not ptr_name and not attachment:
                    raise APValidationError(
                        "Pre-Approval Required: For 'Client Visit' expenses, you must either:\n"
                        "1. Link an Approved 'Pre Travel Request' document, OR\n"
                        "2. Upload a 'Pre-Approval Attachment / Approval Screenshot' of email authorization."
                    )

                if ptr_name:
                    ptr_doc = frappe.db.get_value(
                        "Pre Travel Request",
                        ptr_name,
                        ["employee", "status", "disbursed_advance_amount", "advance_requested"],
                        as_dict=True
                    )
                    if not ptr_doc:
                        raise APValidationError(f"Linked Pre-Travel Request '{ptr_name}' does not exist.")
                    if ptr_doc.employee != self.employee:
                        raise APSecurityError(f"Pre-Travel Request '{ptr_name}' belongs to a different employee ({ptr_doc.employee}).")
                    if ptr_doc.status not in ("Approved", "Claimed"):
                        raise APValidationError(f"Pre-Travel Request '{ptr_name}' cannot be used: status is '{ptr_doc.status}', expected 'Approved'.")
                    ptr_adv = ptr_doc.disbursed_advance_amount or ptr_doc.advance_requested
                    if ptr_adv and (not getattr(self, "advance_amount", None) or flt(self.advance_amount) <= 0):
                        self.advance_amount = flt(ptr_adv)

        elif cat in ("Team Lunch / Outing", "Team Food & Dining (Lunch / Dinner / Movie)"):
            self.claim_category = "Team Lunch / Outing"
            from ap_automation.services import team_bonding_wallet_service
            team_bonding_wallet_service.validate_team_bonding_claim(self)

        elif cat in ("Dinner Allowance", "Late Night Dinner Allowance"):
            self.claim_category = "Dinner Allowance"
            if not getattr(self, "dinner_allowance_amount", None) or flt(self.dinner_allowance_amount) <= 0:
                self.dinner_allowance_amount = 200.0
            if is_submitting and getattr(self, "swipe_out_time", None):
                from ap_automation.services.reimbursement_policy_service import validate_dinner_allowance
                is_valid, msg = validate_dinner_allowance(self.swipe_out_time, self.dinner_allowance_amount or 200.0)
                if not is_valid:
                    raise APValidationError(msg)

        elif cat in ("Branch Expense & Maintenance", "Branch Expenses"):
            self.claim_category = "Branch Expense & Maintenance"

        else:
            self.claim_category = "General Expense"

    def validate_expense_lines(self):
        """Enforces line-level policy rules and bill proof attachment requirements."""
        is_submitting = getattr(self, "docstatus", 0) == 1 or not self._is_draft_or_returned()
        if getattr(self, "claim_category", "") == "Client Visit Travel":
            legs = getattr(self, "client_visit_legs", []) or []
            if is_submitting and not legs:
                raise APValidationError("Client Visit Travel claim must list at least one client visit travel leg.")
            return

        if getattr(self, "claim_category", "") == "Dinner Allowance":
            # Dinner Allowance is a flat ₹200 overtime food entitlement; does not require line items if none added
            lines = getattr(self, "expense_lines", []) or []
            if not lines:
                return

        lines = getattr(self, "expense_lines", []) or []
        is_submitting = getattr(self, "docstatus", 0) == 1 or not self._is_draft_or_returned()

        if not lines:
            if not is_submitting:
                return
            raise APValidationError("Expense Claim must contain at least one expense line item.")

        is_company_line_cat = getattr(self, "claim_category", "") in ("General Expense", "Branch Expense & Maintenance")
        for idx, row in enumerate(lines, start=1):
            if not getattr(row, "expense_date", None):
                row.expense_date = self.posting_date or nowdate()
            if is_company_line_cat and not getattr(row, "company", None) and getattr(self, "company", None):
                row.company = self.company

            merchant = (getattr(row, "merchant_name", "") or "").strip()
            if not merchant:
                if is_submitting:
                    raise APValidationError(f"Row {idx}: Merchant / Service Provider is mandatory.")
                else:
                    row.merchant_name = "General Merchant"

            amt = flt(getattr(row, "amount", 0.0) or 0.0)
            if is_submitting and amt <= 0:
                raise APValidationError(f"Row {idx}: Amount must be positive (Found: INR {amt:,.2f}).")

            # Mandatory proof check upon submission
            if is_submitting and not getattr(row, "receipt_attachment", None):
                raise APValidationError(
                    f"Row {idx} ({merchant} - INR {amt:,.2f}): "
                    "Bill / Tax Receipt attachment is strictly mandatory for every expense line upon submission."
                )

            # GSTIN statutory check if marked B2B
            if getattr(row, "is_b2b", 0):
                gstin = (getattr(row, "merchant_gstin", "") or "").strip().upper()
                if not gstin:
                    raise APValidationError(f"Row {idx}: Merchant GSTIN is mandatory when 'B2B Tax Invoice' is checked.")
                if not GSTIN_REGEX.match(gstin):
                    raise APValidationError(
                        f"Row {idx}: Invalid Merchant GSTIN '{gstin}'. "
                        "Must adhere to 15-character statutory format (e.g. 29AAAAA0000A1Z5)."
                    )
                row.merchant_gstin = gstin

            # Group-Wide Cross-Lane Duplicate Spend Detection
            inv = (getattr(row, "invoice_number", "") or "").strip()
            if merchant and inv and amt > 0:
                inv_hash = calculate_invoice_fingerprint(merchant, inv, amt)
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
                    if c["document_name"] != getattr(self, "name", None):
                        raise APValidationError(
                            f"⚠️ Duplicate Expense Detected on Row {idx}! "
                            f"Invoice '{c['invoice_number']}' for INR {c['amount']:,.2f} at '{merchant}' "
                            f"has already been claimed in Company '{c['company']}' (Voucher: #{c['document_name']}). "
                            f"Duplicate claims across sister companies and expense lanes are strictly blocked."
                        )

    def calculate_settlement_totals(self):
        """Calculates total claimed amount and net payable amount (100% direct reimbursement, no advance)."""
        if getattr(self, "claim_category", "") == "Client Visit Travel":
            legs = getattr(self, "client_visit_legs", []) or []
            total_km = sum(flt(getattr(r, "distance_km", 0.0) or 0.0) for r in legs)
            total_mileage = sum(flt(getattr(r, "leg_amount", 0.0) or 0.0) for r in legs)
            total_tolls = sum(flt(getattr(r, "toll_parking_amount", 0.0) or 0.0) for r in legs)
            per_diem = 0.0
            if getattr(self, "is_per_diem_claimed", 0):
                breakdown = getattr(self, "per_diem_breakdown", []) or []
                if breakdown:
                    for row in breakdown:
                        r_amt = 0.0
                        if getattr(row, "claim_breakfast", 0):
                            r_amt += 100.0
                        if getattr(row, "claim_lunch", 0):
                            r_amt += 200.0
                        if getattr(row, "claim_dinner", 0):
                            r_amt += 200.0
                        row.day_amount = r_amt
                        per_diem += r_amt
                    self.per_diem_days = len(breakdown)
                else:
                    daily_rate = 0.0
                    if getattr(self, "claim_breakfast", 1):
                        daily_rate += 100.0
                    if getattr(self, "claim_lunch", 1):
                        daily_rate += 200.0
                    if getattr(self, "claim_dinner", 1):
                        daily_rate += 200.0
                    days = max(int(getattr(self, "per_diem_days", 1) or 1), 1)
                    per_diem = round(days * daily_rate, 2)
                self.per_diem_amount = round(per_diem, 2)
            else:
                self.per_diem_amount = 0.0

            self.total_trip_distance_km = round(total_km, 2)
            self.total_leg_mileage_amount = round(total_mileage, 2)
            self.total_toll_parking_amount = round(total_tolls, 2)
            total_spend = total_mileage + total_tolls + self.per_diem_amount
            self.travel_calculated_amount = round(total_spend, 2)
        elif getattr(self, "claim_category", "") == "Team Lunch / Outing":
            lines = getattr(self, "expense_lines", []) or []
            gross_spend = sum(flt(getattr(r, "amount", 0.0) or 0.0) for r in lines)
            capped = flt(getattr(self, "capped_claim_amount", 0.0) or 0.0)
            if getattr(self, "participants", None) and capped > 0:
                total_spend = min(gross_spend, capped)
            else:
                total_spend = gross_spend
        elif getattr(self, "claim_category", "") == "Dinner Allowance":
            lines = getattr(self, "expense_lines", []) or []
            line_spend = sum(flt(getattr(r, "amount", 0.0) or 0.0) for r in lines)
            dinner_amt = flt(getattr(self, "dinner_allowance_amount", 0.0) or 0.0)
            if dinner_amt <= 0:
                dinner_amt = 200.0
                self.dinner_allowance_amount = 200.0
            total_spend = line_spend if line_spend > 0 else dinner_amt
        else:
            lines = getattr(self, "expense_lines", []) or []
            line_spend = sum(flt(getattr(r, "amount", 0.0) or 0.0) for r in lines)
            per_diem = 0.0
            if getattr(self, "is_per_diem_claimed", 0):
                breakdown = getattr(self, "per_diem_breakdown", []) or []
                if breakdown:
                    for row in breakdown:
                        r_amt = 0.0
                        if getattr(row, "claim_breakfast", 0):
                            r_amt += 100.0
                        if getattr(row, "claim_lunch", 0):
                            r_amt += 200.0
                        if getattr(row, "claim_dinner", 0):
                            r_amt += 200.0
                        row.day_amount = r_amt
                        per_diem += r_amt
                    self.per_diem_days = len(breakdown)
                else:
                    daily_rate = 0.0
                    if getattr(self, "claim_breakfast", 1):
                        daily_rate += 100.0
                    if getattr(self, "claim_lunch", 1):
                        daily_rate += 200.0
                    if getattr(self, "claim_dinner", 1):
                        daily_rate += 200.0
                    days = max(int(getattr(self, "per_diem_days", 1) or 1), 1)
                    per_diem = round(days * daily_rate, 2)
                self.per_diem_amount = round(per_diem, 2)
            else:
                self.per_diem_amount = 0.0

            total_spend = line_spend + self.per_diem_amount

        self.total_claim_amount = round(total_spend, 2)
        cur_status = getattr(self, "status", "Draft")
        is_pre_audit = cur_status in (
            "Draft", "Not Saved", "Returned to Employee", "Returned for Correction",
            "Pending Employee Resubmission", "Pending Manager", "Pending Manager Approval",
            "Pending Receptionist", "Pending Receptionist Verification",
            "Pending Admin L1", "Pending Admin L1 Review",
            "Pending Admin L2", "Pending Admin L2 Sign-Off",
            "Admin L2 Approved", "Queued in Admin Batch", None,
        )
        cur_sanc = flt(getattr(self, "sanctioned_amount", 0.0) or 0.0)
        # Keep sanctioned_amount synced with total_claim_amount whenever pre-audit, unset, or stale (> total_claim_amount)
        if is_pre_audit or cur_sanc <= 0 or cur_sanc > self.total_claim_amount:
            self.sanctioned_amount = self.total_claim_amount
        advance = flt(getattr(self, "advance_amount", 0.0) or 0.0)
        self.net_payable_amount = max(round(flt(self.sanctioned_amount) - advance, 2), 0.0)
        self.total_amount = self.net_payable_amount

    def _mark_linked_pre_travel_claimed(self):
        """Marks linked Pre-Travel Request as Claimed upon final submission."""
        ptr = getattr(self, "pre_travel_request", None)
        if ptr and frappe.db.exists("Pre Travel Request", ptr):
            frappe.db.set_value("Pre Travel Request", ptr, "status", "Claimed", update_modified=False)

    def _unmark_linked_pre_travel_claimed(self):
        """Reverts Pre-Travel Request status to Approved if claim is cancelled."""
        ptr = getattr(self, "pre_travel_request", None)
        if ptr and frappe.db.exists("Pre Travel Request", ptr):
            frappe.db.set_value("Pre Travel Request", ptr, "status", "Approved", update_modified=False)

    def _register_line_spend_fingerprints(self):
        """Registers line items into AP Spend Fingerprint ledger."""
        for row in (self.expense_lines or []):
            merchant = getattr(row, "merchant_name", "")
            inv = getattr(row, "invoice_number", "")
            amt = flt(getattr(row, "amount", 0.0) or 0.0)
            if merchant and inv and amt > 0:
                inv_hash = calculate_invoice_fingerprint(merchant, inv, amt)
                if not frappe.db.exists("AP Spend Fingerprint", {"fingerprint_hash": inv_hash, "tier": "EXACT_INVOICE"}):
                    frappe.get_doc({
                        "doctype": "AP Spend Fingerprint",
                        "fingerprint_hash": inv_hash,
                        "tier": "EXACT_INVOICE",
                        "company": self.company,
                        "document_type": self.doctype,
                        "document_name": self.name,
                        "payee_name": merchant,
                        "invoice_number": inv,
                        "amount": amt,
                        "status": "ACTIVE"
                    }).insert(ignore_permissions=True)

    def _release_line_spend_fingerprints(self):
        """Releases line item fingerprints if document is cancelled."""
        frappe.db.sql(
            "UPDATE `tabAP Spend Fingerprint` SET status = 'RELEASED' WHERE document_name = %s AND document_type = %s",
            (self.name, self.doctype)
        )

    def auto_link_and_unlock_receipt_files(self):
        """
        Permanent Auto-Link & Public Access Assurance Hook:
        Ensures all uploaded receipt files (child rows & parent pre-approval screenshot)
        are properly linked to this document in tabFile and marked is_private=0.
        This permanently eliminates 403 Forbidden errors for all approvers across all workflow stages
        (Manager, Receptionist, Admin L1/L2, Accounts L1/L2, Payment Releaser).
        """
        if self.is_new():
            return

        file_urls = []
        # 1. Line item proofs
        for row in (getattr(self, "expense_lines", []) or []):
            for fld in ("receipt_attachment", "payment_proof_attachment", "additional_proof_attachment", "attach_receipt"):
                att = getattr(row, fld, None)
                if att and isinstance(att, str) and att.strip():
                    file_urls.append(att.strip())

        # 2. Travel leg proofs
        for leg in (getattr(self, "client_visit_legs", []) or []):
            for fld in ("receipt_attachment", "payment_proof_attachment", "additional_proof_attachment", "toll_parking_receipt", "odometer_proof"):
                att = getattr(leg, fld, None)
                if att and isinstance(att, str) and att.strip():
                    file_urls.append(att.strip())

        # 3. Parent pre-approval screenshot & Activity photo
        for fld in ("pre_approval_attachment", "activity_photo"):
            parent_att = getattr(self, fld, None)
            if parent_att and isinstance(parent_att, str) and parent_att.strip():
                file_urls.append(parent_att.strip())

        for url in file_urls:
            file_name = url.split("/")[-1]
            files = frappe.get_all(
                "File",
                filters={"file_url": ["like", f"%{file_name}"]},
                fields=["name", "attached_to_name", "attached_to_doctype", "is_private"]
            )
            for f in files:
                updates = {}
                if f.get("attached_to_name") != self.name or f.get("attached_to_doctype") != self.doctype:
                    updates["attached_to_doctype"] = self.doctype
                    updates["attached_to_name"] = self.name
                    updates["attached_to_field"] = "expense_lines"
                if f.get("is_private") != 0:
                    updates["is_private"] = 0

                if updates:
                    frappe.db.set_value("File", f["name"], updates, update_modified=False)




@frappe.whitelist()
def trigger_reimbursement_payment_release_notification(claim_name: str):
    """
    Maker-Checker Handoff:
    Invoked by the Maker (Accounts) after uploading the Employee Reimbursement disbursal file to the IDFC Portal.
    Dynamically resolves the designated AP Director (TO) and Accounts Director (CC) strictly from the AP Approval Matrix,
    stamps immutable audit logs, updates payment release flags, and sends official notification email with direct voucher link.
    """
    if not claim_name:
        frappe.throw(frappe._("Claim Name is required."))

    doc = frappe.get_doc("Employee Reimbursement Claim", claim_name)
    user = frappe.session.user

    allowed_roles = {
        "Accounts Director", "Accounts L1 Auditor", "Accounts User", "Accounts Manager",
        "Payment Releaser", "AP Director", "System Manager", "Administrator"
    }
    user_roles = set(frappe.get_roles(user))
    if not (allowed_roles & user_roles) and user != "Administrator":
        frappe.throw(frappe._("You do not have permission to trigger payment release notifications."))

    valid_statuses = ("Approved for Payment", "Ready for Payment Batch", "Queued in Batch", "Queued in Admin Batch", "Paid")
    if doc.status not in valid_statuses:
        frappe.throw(frappe._("Claim {0} must be in 'Approved for Payment' to trigger payment release.").format(claim_name))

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
        "payment_release_notified_on": frappe.utils.now_datetime(),
        "payment_release_maker": user,
        "payment_releaser": releaser if releaser and not getattr(doc, "payment_releaser", None) else getattr(doc, "payment_releaser", None)
    }, update_modified=False)

    # Append to approval trail if present
    if hasattr(doc, "append") and hasattr(doc, "approval_trail"):
        doc.append("approval_trail", {
            "level_number": 6,
            "level_name": "Maker-Checker: IDFC Upload & Payment Release Notification",
            "action_taken_by": user,
            "action": "APPROVED",
            "action_timestamp": frappe.utils.now_datetime(),
            "remarks": f"Uploaded to IDFC Bank Portal by {user}. Payout authorization request dispatched to AP Director ({releaser})."
        })

    doc.save(ignore_permissions=True)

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
        "claim_name": doc.name,
        "releaser": releaser,
        "accounts_director": ad,
        "message": frappe._("Payment Release notification sent! AP Director ({0}) has been notified.").format(releaser_display)
    }


@frappe.whitelist()
def get_employee_claim_profile(employee: Optional[str] = None, user_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Whitelisted API: Safely retrieves employee master and bank details for claim creation and auditing,
    completely bypassing HRMS permission locks for Accounts, Auditors, and AP Directors.
    """
    if not employee and not user_id:
        user_id = frappe.session.user

    emp_name = None
    if employee:
        emp_name = employee
    elif user_id:
        emp_name = frappe.db.get_value("Employee", {"user_id": user_id, "status": "Active"}, "name")
        if not emp_name:
            emp_name = frappe.db.get_value("Employee", {"user_id": user_id}, "name")

    if not emp_name or not frappe.db.exists("Employee", emp_name):
        return {}

    emp = frappe.get_doc("Employee", emp_name)
    ifsc_val = getattr(emp, "custom_ifsc_code", None) or getattr(emp, "ifsc_code", None) or ""

    mgr_name = ""
    mgr_user_id = ""
    if emp.reports_to and frappe.db.exists("Employee", emp.reports_to):
        mgr_name = frappe.db.get_value("Employee", emp.reports_to, "employee_name") or ""
        mgr_user_id = frappe.db.get_value("Employee", emp.reports_to, "user_id") or ""

    return {
        "name": emp.name,
        "employee_name": emp.employee_name or "",
        "company": emp.company or "",
        "department": emp.department or "",
        "reports_to": emp.reports_to or "",
        "reporting_manager_name": mgr_name,
        "manager_user_id": mgr_user_id,
        "user_id": emp.user_id or "",
        "bank_name": getattr(emp, "bank_name", None) or "",
        "bank_account_number": getattr(emp, "bank_ac_no", None) or "",
        "bank_ifsc_code": ifsc_val
    }


@frappe.whitelist()
def get_pre_travel_details(pre_travel_name: str) -> Dict[str, Any]:
    """Returns details and planned client visit stops of a Pre-Travel Request for the approver pop-up dialog."""
    if not pre_travel_name:
        return {}
    if not frappe.db.exists("Pre Travel Request", pre_travel_name):
        return {}
    ptr = frappe.get_doc("Pre Travel Request", pre_travel_name)
    return {
        "name": ptr.name,
        "employee": ptr.employee,
        "employee_name": ptr.employee_name,
        "company": ptr.company,
        "department": getattr(ptr, "department", ""),
        "destination_city": ptr.destination_city,
        "departure_date": str(ptr.departure_date or ""),
        "return_date": str(ptr.return_date or ""),
        "trip_purpose": ptr.trip_purpose,
        "estimated_budget": flt(ptr.estimated_budget),
        "advance_requested": flt(ptr.advance_requested),
        "disbursed_advance_amount": flt(ptr.disbursed_advance_amount),
        "status": ptr.status,
        "reporting_manager_name": getattr(ptr, "reporting_manager_name", ""),
        "planned_client_visits": [
            {
                "visit_date": str(v.visit_date or ""),
                "client_name": v.client_name or "",
                "client_code": v.client_code or "",
                "client_phone": v.client_phone or "",
                "from_location": v.from_location or "",
                "to_location": v.to_location or "",
                "purpose": v.purpose or "",
            }
            for v in (ptr.planned_client_visits or [])
        ]
    }


@frappe.whitelist()
def check_duplicate_invoice_number(invoice_number: str, current_claim: str = None):
    """Checks if an invoice number already exists in another non-cancelled Employee Reimbursement Claim."""
    inv = (invoice_number or "").strip()
    if not inv:
        return {"duplicate": False}

    filters = {"invoice_number": inv, "docstatus": ["<", 2]}
    if current_claim:
        filters["parent"] = ["!=", current_claim]

    existing = frappe.db.get_value("Employee Reimbursement Item", filters, "parent")
    if existing:
        return {
            "duplicate": True,
            "existing_claim": existing,
            "message": f"Invoice Number '{inv}' is already used in Claim #{existing}."
        }
    return {"duplicate": False}
