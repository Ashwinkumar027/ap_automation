# -*- coding: utf-8 -*-
# Copyright (c) 2026, Quanti and contributors
# For license information, please see license.txt

"""
End-to-End Test Suite for Employee Reimbursement and Pre-Travel Workflow:
- Isolated Test IDs (TEST-EMP-001, TEST-MGR-001, TEST-PART-002, TEST-PART-003)
- Pre-Travel Request (Zero Advance, estimated budget optional and hidden, approval, claim link)
- Category 1: Client Visit and Multi-Stop Travel (Car @ Rs 9/km, Bike @ Rs 3.50/km, Tolls, Per Diem)
- Category 2: Team Lunch / Outing (Headcount Caps, Urban Rs 1,250 vs Rural Rs 1,000, Photo and Participants)
- Category 3: Late Night Dinner Allowance (Swipe-out gate >= 21:30, Rs 200 cap)
- Category 4: General Business Expense (Mandatory receipts, B2B GSTIN regex, Advance deduction, Duplicates)
- Category 5: Branch Expense and Full 5-Tier Approval Lifecycle (Submit -> L1 -> L2 -> Return -> Resubmit -> Accounts L1 -> Director Sanction)
"""

import sys
import unittest
from datetime import datetime, time
import frappe
from frappe.utils import today, add_days, nowdate, flt
from ap_automation.exceptions import APValidationError, APSecurityError
from ap_automation.services import (
    reimbursement_policy_service,
    employee_claim_approval_service,
    pre_travel_service,
    team_bonding_wallet_service,
    hrms_hierarchy_service
)


class TestEmployeeReimbursementFullE2E(unittest.TestCase):
    test_ptr_name = None

    @classmethod
    def setUpClass(cls):
        # Mute emails and set test flag
        frappe.flags.in_test = True
        frappe.flags.mute_emails = True
        frappe.set_user("Administrator")

        # Reload doctypes to ensure latest JSON definitions are active
        frappe.reload_doc("ap_automation", "doctype", "pre_travel_request")
        frappe.reload_doc("ap_automation", "doctype", "employee_reimbursement_claim")

        # Determine active company
        cls.company = frappe.db.get_value("Company", {"name": "Anshul A Gupta & Associates"}, "name")
        if not cls.company:
            cls.company = frappe.db.get_value("Company", {}, "name")

        # Setup Test Users and Employees
        cls.setup_test_fixtures()

    @classmethod
    def setup_test_fixtures(cls):
        """Ensures isolated test users and employee records exist."""
        # 1. Test Manager
        cls.mgr_user = "test_mgr_reviewer@example.com"
        cls.mgr_emp_id = "TEST-MGR-001"
        cls._ensure_user(cls.mgr_user, "Test Manager", ["Employee", "Admin L1 Approver", "Admin Manager"])
        cls._ensure_employee(cls.mgr_emp_id, "Test Manager", cls.mgr_user, cls.company, branch="Bangalore")

        # 2. Test Employee (Claimant)
        cls.emp_user = "test_emp_claimant@example.com"
        cls.emp_id = "TEST-EMP-001"
        cls._ensure_user(cls.emp_user, "Test Claimant Employee", ["Employee"])
        cls._ensure_employee(
            cls.emp_id,
            "Test Claimant Employee",
            cls.emp_user,
            cls.company,
            reports_to=cls.mgr_emp_id,
            branch="Bangalore",
            bank_ac_no="987654321098",
            ifsc_code="HDFC0001234",
            bank_name="HDFC Bank"
        )

        # 3. Test Participant 2 (Urban - Bangalore)
        cls.part2_user = "test_participant_2@example.com"
        cls.part2_emp_id = "TEST-PART-002"
        cls._ensure_user(cls.part2_user, "Test Urban Participant", ["Employee"])
        cls._ensure_employee(cls.part2_emp_id, "Test Urban Participant", cls.part2_user, cls.company, branch="Bangalore")

        # 4. Test Participant 3 (Rural - Namakkal)
        cls.part3_user = "test_participant_3@example.com"
        cls.part3_emp_id = "TEST-PART-003"
        cls._ensure_user(cls.part3_user, "Test Rural Participant", ["Employee"])
        cls._ensure_employee(cls.part3_emp_id, "Test Rural Participant", cls.part3_user, cls.company, branch="Namakkal")

        # 5. Admin L2 Approver User
        cls.admin_l2_user = "test_admin_approver@example.com"
        cls._ensure_user(cls.admin_l2_user, "Test Admin Approver", ["Admin L2 Approver", "Admin Manager"])

        # 6. Accounts L1 Auditor User
        cls.accounts_auditor_user = "test_accounts_auditor@example.com"
        cls._ensure_user(cls.accounts_auditor_user, "Test Accounts Auditor", ["Accounts L1 Auditor", "Accounts User"])

        # 7. Director Sanctioner User
        cls.director_user = "test_director_sanctioner@example.com"
        cls._ensure_user(cls.director_user, "Test Director Sanctioner", ["Accounts Director", "Payment Releaser"])

        frappe.db.commit()

    @classmethod
    def _ensure_user(cls, email, full_name, roles):
        if not frappe.db.exists("User", email):
            user = frappe.new_doc("User")
            user.email = email
            user.first_name = full_name
            user.send_welcome_email = 0
            user.enabled = 1
            user.insert(ignore_permissions=True)
        else:
            frappe.db.set_value("User", email, "enabled", 1)

        user_doc = frappe.get_doc("User", email)
        for r in roles:
            if not any(ur.role == r for ur in user_doc.roles):
                user_doc.append("roles", {"role": r})
        user_doc.save(ignore_permissions=True)

    @classmethod
    def _ensure_employee(cls, emp_id, emp_name, user_id, company, reports_to=None, branch="Bangalore", bank_ac_no="987654321098", ifsc_code="HDFC0001234", bank_name="HDFC Bank"):
        if frappe.db.exists("Employee", emp_id):
            emp = frappe.get_doc("Employee", emp_id)
            emp.employee_name = emp_name
            emp.user_id = user_id
            emp.company = company
            emp.status = "Active"
            emp.branch = branch
            if reports_to:
                emp.reports_to = reports_to
            emp.bank_ac_no = bank_ac_no
            emp.bank_name = bank_name
            emp.ifsc_code = ifsc_code
            emp.custom_ifsc_code = ifsc_code
            emp.flags.ignore_mandatory = True
            emp.flags.ignore_links = True
            emp.save(ignore_permissions=True)
            return emp_id
        else:
            emp = frappe.new_doc("Employee")
            emp.first_name = emp_name
            emp.employee_name = emp_name
            emp.user_id = user_id
            emp.company = company
            emp.status = "Active"
            emp.branch = branch
            if reports_to:
                emp.reports_to = reports_to
            emp.bank_ac_no = bank_ac_no
            emp.bank_name = bank_name
            emp.ifsc_code = ifsc_code
            emp.custom_ifsc_code = ifsc_code
            emp.flags.ignore_mandatory = True
            emp.flags.ignore_links = True
            emp.insert(ignore_permissions=True, ignore_links=True)
            if emp.name != emp_id:
                frappe.rename_doc("Employee", emp.name, emp_id, force=True)
            return emp_id

    # =========================================================================
    # PART 1: PRE-TRAVEL REQUEST TESTS (VERIFY FIX: ESTIMATED BUDGET OPTIONAL)
    # =========================================================================

    def test_01_pre_travel_request_without_estimated_budget(self):
        """Verifies Pre-Travel Request saves cleanly with estimated_budget omitted/zero (Fix verification)."""
        frappe.set_user(self.emp_user)
        ptr = frappe.new_doc("Pre Travel Request")
        ptr.employee = self.emp_id
        ptr.destination_city = "Mumbai"
        ptr.departure_date = today()
        ptr.return_date = add_days(today(), 2)
        ptr.trip_purpose = "Client Quarterly Strategy Review"
        # Notice: estimated_budget is omitted (None/0) - our fix removed reqd: 1 and made it hidden
        ptr.advance_requested = 3000.0 # Will be auto-zeroed by Zero Advance policy

        # Add 2 planned client visits: Existing client and new lead
        ptr.append("planned_client_visits", {
            "visit_date": today(),
            "client_type": "Existing Client",
            "client_code": "CL-MUM-1001",
            "client_name": "Tata Consultancy Services",
            "client_phone": "9876543210",
            "from_location": "Bandra Kurla Complex",
            "to_location": "TCS Olympus Thane",
            "purpose": "Quarterly Service Review"
        })
        ptr.append("planned_client_visits", {
            "visit_date": add_days(today(), 1),
            "client_type": "New Prospect / Lead",
            "client_name": "Reliance Retail Tech Lead",
            "client_phone": "9811223344",
            "from_location": "TCS Olympus Thane",
            "to_location": "Reliance Corporate Park Navi Mumbai",
            "purpose": "Scope Pitch"
        })

        ptr.insert(ignore_permissions=True)
        frappe.db.commit()

        # Reload and assertions
        ptr.reload()
        self.assertEqual(ptr.status, "Draft")
        self.assertEqual(flt(ptr.advance_requested), 0.0, "Zero advance policy must enforce advance_requested = 0.0")
        self.assertEqual(flt(ptr.disbursed_advance_amount), 0.0, "Disbursed advance must be 0.0")
        self.assertEqual(ptr.reporting_manager, self.mgr_emp_id, "Reporting manager must be auto-fetched")
        self.assertEqual(len(ptr.planned_client_visits), 2)
        self.assertEqual(ptr.planned_client_visits[0].client_code, "CL-MUM-1001")
        self.assertEqual(ptr.planned_client_visits[1].client_name, "Reliance Retail Tech Lead")

        # Test Workflow: Submit to Manager
        pre_travel_service.submit_pre_travel_request(ptr.name)
        ptr.reload()
        self.assertEqual(ptr.status, "Pending Manager Approval")

        # Test Workflow: Manager Approval
        frappe.set_user(self.mgr_user)
        pre_travel_service.approve_pre_travel_request(ptr.name, comments="Approved for business travel.")
        ptr.reload()
        self.assertEqual(ptr.status, "Approved")

        # Set reference on class for linking in test_05
        TestEmployeeReimbursementFullE2E.test_ptr_name = ptr.name
        frappe.set_user("Administrator")

    # =========================================================================
    # PART 2: CATEGORY 1 - CLIENT VISIT & MULTI-STOP TRAVEL
    # =========================================================================

    def test_02_client_visit_mileage_car_metro_and_non_metro(self):
        """Verify Category 1: Car Travel Policy (Metro @ Rs 9/km + Per Diem Rs 500, Non-Metro @ Rs 8/km)."""
        # Metro calculation: 250 km @ Rs 9.00 = Rs 2,250 + Rs 500 per diem = Rs 2,750
        res_metro = reimbursement_policy_service.calculate_travel_allowance(
            distance_km=250.0,
            mode_of_travel="Car",
            city_tier="Metro Cities",
            is_per_diem_claimed=True,
            per_diem_amount=500.0
        )
        self.assertEqual(res_metro["rate_per_km"], 9.00)
        self.assertEqual(res_metro["travel_calculated_amount"], 2250.00)
        self.assertEqual(res_metro["per_diem_amount"], 500.00)
        self.assertEqual(res_metro["total_travel_claim"], 2750.00)

        # Non-Metro calculation: 250 km @ Rs 8.00 = Rs 2,000
        res_non_metro = reimbursement_policy_service.calculate_travel_allowance(
            distance_km=250.0,
            mode_of_travel="Car",
            city_tier="Non-Metro Cities"
        )
        self.assertEqual(res_non_metro["rate_per_km"], 8.00)
        self.assertEqual(res_non_metro["travel_calculated_amount"], 2000.00)

    def test_03_client_visit_mileage_bike_metro_and_non_metro(self):
        """Verify Category 1: Two-Wheeler Travel Policy (Metro @ Rs 3.50/km, Non-Metro @ Rs 3.00/km)."""
        res_metro = reimbursement_policy_service.calculate_travel_allowance(
            distance_km=100.0,
            mode_of_travel="Two-Wheeler",
            city_tier="Metro Cities"
        )
        self.assertEqual(res_metro["rate_per_km"], 3.50)
        self.assertEqual(res_metro["travel_calculated_amount"], 350.00)

        res_non_metro = reimbursement_policy_service.calculate_travel_allowance(
            distance_km=100.0,
            mode_of_travel="Two-Wheeler",
            city_tier="Non-Metro Cities"
        )
        self.assertEqual(res_non_metro["rate_per_km"], 3.00)
        self.assertEqual(res_non_metro["travel_calculated_amount"], 300.00)

    def test_04_multi_leg_client_itinerary_with_tolls_and_per_diem(self):
        """Verify Multi-Stop Client Visit Itinerary (3 stops: 15km, 25km, 20km = 60km, Toll Rs 100, Per Diem Rs 500)."""
        legs = [
            {"client_name": "TCS Whitefield", "from_location": "Office", "to_location": "TCS", "mode_of_travel": "Two-Wheeler", "city_tier": "Metro Cities", "distance_km": 15.0, "toll_parking_amount": 25.0},
            {"client_name": "Infosys EC", "from_location": "TCS", "to_location": "Infosys", "mode_of_travel": "Two-Wheeler", "city_tier": "Metro Cities", "distance_km": 25.0, "toll_parking_amount": 45.0},
            {"client_name": "Wipro Sarjapur", "from_location": "Infosys", "to_location": "Wipro", "mode_of_travel": "Two-Wheeler", "city_tier": "Metro Cities", "distance_km": 20.0, "toll_parking_amount": 30.0}
        ]
        res = reimbursement_policy_service.calculate_multi_leg_itinerary(
            legs=legs,
            is_per_diem_claimed=True,
            per_diem_days=1,
            per_diem_daily_rate=500.0
        )
        self.assertEqual(res["total_trip_distance_km"], 60.0)
        self.assertEqual(res["total_leg_mileage_amount"], 210.00) # 60 * 3.50 = 210.00
        self.assertEqual(res["total_toll_parking_amount"], 100.00) # 25 + 45 + 30 = 100.00
        self.assertEqual(res["per_diem_amount"], 500.00)
        self.assertEqual(res["travel_calculated_amount"], 810.00)

    def test_05_client_visit_claim_linking_pre_travel_and_marking_claimed(self):
        """Verify Category 1 Claim: Links to approved Pre-Travel Request and marks it Claimed on submit."""
        frappe.set_user(self.emp_user)
        claim = frappe.new_doc("Employee Reimbursement Claim")
        claim.employee = self.emp_id
        claim.claim_category = "Client Visit Travel"
        claim.pre_travel_request = TestEmployeeReimbursementFullE2E.test_ptr_name
        claim.destination_city = "Mumbai"
        claim.trip_purpose = "Client Strategy Review"

        claim.append("client_visit_legs", {
            "visit_date": today(),
            "client_code": "CL-MUM-1001",
            "client_name": "Tata Consultancy Services",
            "from_location": "Bandra Kurla Complex",
            "to_location": "TCS Olympus Thane",
            "mode_of_travel": "Car",
            "city_tier": "Metro Cities",
            "distance_km": 30.0,
            "rate_per_km": 9.0,
            "leg_amount": 270.0,
            "toll_parking_amount": 80.0
        })

        claim.insert(ignore_permissions=True)
        claim.reload()
        self.assertEqual(claim.travel_calculated_amount, 350.00) # 270 + 80
        self.assertEqual(claim.net_payable_amount, 350.00)

        # On submit, linked Pre Travel Request must be marked 'Claimed'
        claim.docstatus = 1
        claim.on_submit()
        ptr_status = frappe.db.get_value("Pre Travel Request", TestEmployeeReimbursementFullE2E.test_ptr_name, "status")
        self.assertEqual(ptr_status, "Claimed")

        frappe.set_user("Administrator")

    # =========================================================================
    # PART 3: CATEGORY 2 - TEAM LUNCH / OUTING (BUDGET CAPPING & PARTICIPANTS)
    # =========================================================================

    def test_06_team_lunch_urban_and_rural_headcount_caps(self):
        """Verify Category 2: Urban Branch cap Rs 1,250 vs Rural Branch cap Rs 1,000."""
        # Check Urban Cap for TEST-EMP-001 (Bangalore)
        _, cap_urban, is_urban = team_bonding_wallet_service.get_employee_location_and_cap(self.emp_id)
        self.assertEqual(cap_urban, 1250.00)
        self.assertTrue(is_urban)

        # Check Rural Cap for TEST-PART-003 (Namakkal)
        _, cap_rural, is_rural = team_bonding_wallet_service.get_employee_location_and_cap(self.part3_emp_id)
        self.assertEqual(cap_rural, 1000.00)
        self.assertFalse(is_rural)

    def test_07_team_lunch_split_and_excess_calculation(self):
        """Verify Category 2: 3 Participants (2 Urban Rs 1250 + 1 Rural Rs 1000 = Rs 3,500 Cap). Bill Rs 4,200 -> Capped Rs 3,500, Excess Rs 700."""
        claim = frappe.new_doc("Employee Reimbursement Claim")
        claim.employee = self.emp_id
        claim.claim_category = "Team Lunch / Outing"
        claim.posting_date = today()
        claim.activity_date = today()

        # Add 3 participants
        claim.append("participants", {"employee_id": self.emp_id})
        claim.append("participants", {"employee_id": self.part2_emp_id})
        claim.append("participants", {"employee_id": self.part3_emp_id})

        claim.append("expense_lines", {
            "expense_date": today(),
            "merchant_name": "Barbeque Nation",
            "amount": 4200.00,
            "receipt_attachment": "/files/team_lunch_bill.pdf"
        })

        split_res = team_bonding_wallet_service.calculate_team_claim_split(claim)
        self.assertEqual(split_res["total_gross_cap"], 3500.00) # 1250 + 1250 + 1000 = 3500
        self.assertEqual(split_res["capped_claim_amount"], 3500.00)
        self.assertEqual(split_res["excess_amount"], 700.00) # 4200 - 3500 = 700

    def test_08_team_lunch_mandatory_photo_and_duplicate_participant_guard(self):
        """Verify Category 2: Submission requires activity photo and blocks duplicate participants."""
        claim = frappe.new_doc("Employee Reimbursement Claim")
        claim.employee = self.emp_id
        claim.claim_category = "Team Lunch / Outing"
        claim.docstatus = 1 # Simulating submission
        claim.status = "Pending Admin L1"

        # Duplicate participant check
        claim.append("participants", {"employee_id": self.emp_id})
        claim.append("participants", {"employee_id": self.emp_id}) # Duplicate!

        with self.assertRaises(frappe.ValidationError):
            team_bonding_wallet_service.validate_team_bonding_claim(claim)

        # Clear duplicate and test missing activity photo
        claim.participants = []
        claim.append("participants", {"employee_id": self.emp_id})
        claim.append("participants", {"employee_id": self.part2_emp_id})
        claim.activity_photo = None # Missing photo!

        with self.assertRaises(frappe.ValidationError):
            team_bonding_wallet_service.validate_team_bonding_claim(claim)

    # =========================================================================
    # PART 4: CATEGORY 3 - LATE NIGHT DINNER ALLOWANCE
    # =========================================================================

    def test_09_dinner_allowance_swipe_out_time_validation(self):
        """Verify Category 3: Shift end gate >= 21:30 (9:30 PM). Passes for 22:15, fails for 19:15."""
        # 10:15 PM -> PASS
        valid, msg = reimbursement_policy_service.validate_dinner_allowance("10:15 PM", 200.0)
        self.assertTrue(valid, f"Expected 10:15 PM to pass, got: {msg}")

        # 22:30:00 (24-hour) -> PASS
        valid, msg = reimbursement_policy_service.validate_dinner_allowance("22:30:00", 200.0)
        self.assertTrue(valid)

        # 7:15 PM (19:15) -> FAIL
        valid, msg = reimbursement_policy_service.validate_dinner_allowance("07:15 PM", 200.0)
        self.assertFalse(valid)
        self.assertIn("past 9:30 PM", msg)

        # Exceeds cap (Rs 600 > Rs 500 cap) -> FAIL
        valid, msg = reimbursement_policy_service.validate_dinner_allowance("22:30:00", 600.0)
        self.assertFalse(valid)
        self.assertIn("exceeds standard policy cap", msg)

    def test_10_dinner_allowance_claim_direct_settlement(self):
        """Verify Category 3 Claim: Auto-assigns flat Rs 200 allowance without mandatory line items."""
        claim = frappe.new_doc("Employee Reimbursement Claim")
        claim.employee = self.emp_id
        claim.claim_category = "Dinner Allowance"
        claim.swipe_out_time = "10:15 PM"
        claim.validate()

        self.assertEqual(claim.dinner_allowance_amount, 200.00)
        self.assertEqual(claim.total_claim_amount, 200.00)
        self.assertEqual(claim.net_payable_amount, 200.00)

    # =========================================================================
    # PART 5: CATEGORY 4 - GENERAL BUSINESS EXPENSE & STATUTORY CHECKS
    # =========================================================================

    def test_11_general_expense_mandatory_receipt_enforcement(self):
        """Verify Category 4: Missing receipt on submission strictly raises APValidationError."""
        claim = frappe.new_doc("Employee Reimbursement Claim")
        claim.employee = self.emp_id
        claim.claim_category = "General Expense"
        claim.status = "Pending Admin L1" # Non-draft
        claim.docstatus = 1 # Submitting
        claim.append("expense_lines", {
            "expense_date": today(),
            "merchant_name": "Staples Supplies",
            "amount": 1200.00,
            "receipt_attachment": None # Missing receipt
        })

        with self.assertRaises(APValidationError) as ctx:
            claim.validate_expense_lines()
        self.assertIn("strictly mandatory", str(ctx.exception))

    def test_12_general_expense_b2b_gstin_statutory_validation(self):
        """Verify Category 4: Statutory 15-character GSTIN regex validation."""
        claim = frappe.new_doc("Employee Reimbursement Claim")
        claim.employee = self.emp_id
        claim.claim_category = "General Expense"
        claim.docstatus = 1
        claim.status = "Pending Admin L1"

        # Invalid GSTIN format
        claim.append("expense_lines", {
            "expense_date": today(),
            "merchant_name": "Dell Technologies",
            "amount": 25000.00,
            "is_b2b": 1,
            "merchant_gstin": "INVALID_GSTIN_123", # Malformed
            "receipt_attachment": "/files/dell_invoice.pdf"
        })

        with self.assertRaises(APValidationError) as ctx:
            claim.validate_expense_lines()
        self.assertIn("Invalid Merchant GSTIN", str(ctx.exception))

        # Correct 15-character GSTIN format passes
        claim.expense_lines[0].merchant_gstin = "29AAAAA0000A1Z5"
        claim.validate_expense_lines()
        self.assertEqual(claim.expense_lines[0].merchant_gstin, "29AAAAA0000A1Z5")

    def test_13_general_expense_advance_deduction_math(self):
        """Verify Category 4: Advance Deduction Math: Net Payable = max(Total Claim - Advance, 0)."""
        claim = frappe.new_doc("Employee Reimbursement Claim")
        claim.employee = self.emp_id
        claim.claim_category = "General Expense"
        claim.advance_amount = 1500.00
        claim.append("expense_lines", {
            "expense_date": today(),
            "merchant_name": "Amazon Business",
            "amount": 4000.00,
            "receipt_attachment": "/files/amazon_invoice.pdf"
        })
        claim.calculate_settlement_totals()
        self.assertEqual(claim.total_claim_amount, 4000.00)
        self.assertEqual(claim.advance_amount, 1500.00)
        self.assertEqual(claim.net_payable_amount, 2500.00) # 4000 - 1500

    # =========================================================================
    # PART 6: CATEGORY 5 & FULL 5-TIER APPROVAL LIFECYCLE
    # =========================================================================

    def test_14_branch_expense_and_full_approval_lifecycle(self):
        """
        Verify Category 5 & Full Enterprise Approval Pipeline:
        1. Submit Claim -> Pending Admin L1
        2. Admin L1 Approve -> Pending Admin L2
        3. Admin Flexible Return -> Returned to Employee
        4. Direct Resubmit Bypass -> Pending Admin L2
        5. Admin L2 Sign-Off -> Submitted (Dispatched to Accounts)
        6. Accounts L1 Audit -> L1 Verified
        7. Director Sanction -> Approved for Payment
        """
        frappe.set_user(self.emp_user)
        claim = frappe.new_doc("Employee Reimbursement Claim")
        claim.employee = self.emp_id
        claim.claim_category = "Branch Expense & Maintenance"
        claim.append("expense_lines", {
            "expense_date": today(),
            "merchant_name": "Urban Company Facility Care",
            "amount": 3500.00,
            "receipt_attachment": "/files/uc_receipt.pdf",
            "payment_mode_used": "GPAY / UPI"
        })
        claim.insert(ignore_permissions=True)
        frappe.db.commit()
        voucher = claim.name

        # Stage 1: Employee submits
        res1 = employee_claim_approval_service.submit_claim(voucher)
        self.assertEqual(res1["new_status"], "Pending Admin L1")

        # Stage 2: Admin L1 approves
        frappe.set_user(self.mgr_user)
        res2 = employee_claim_approval_service.approve_admin_l1(voucher, comments="Admin L1 verified facility repairs.")
        self.assertEqual(res2["new_status"], "Pending Admin L2")

        # Stage 3: Admin L2 returns for clarification
        frappe.set_user(self.admin_l2_user)
        res_ret = employee_claim_approval_service.return_claim_admin(voucher, reason="Please clarify scope of plumbing work.", return_to="Employee")
        self.assertEqual(res_ret["new_status"], "Returned to Employee")

        # Stage 4: Employee direct resubmit bypass to Admin L2
        frappe.set_user(self.emp_user)
        res_resub = employee_claim_approval_service.resubmit_direct_to_admin_l2(voucher)
        self.assertEqual(res_resub["new_status"], "Pending Admin L2")

        # Stage 5: Admin L2 Head signs off
        frappe.set_user(self.admin_l2_user)
        res3 = employee_claim_approval_service.approve_admin_l2(voucher, comments="Admin L2 signed off after clarification.")
        self.assertEqual(res3["new_status"], "Submitted")

        # Stage 6: Accounts L1 Audit
        frappe.set_user(self.accounts_auditor_user)
        res4 = employee_claim_approval_service.audit_accounts_l1(voucher, comments="Accounts L1 audited tax & receipts.")
        self.assertEqual(res4["new_status"], "L1 Verified")

        # Stage 7: Director Payment Sanction
        frappe.set_user(self.director_user)
        res5 = employee_claim_approval_service.sanction_accounts_director(voucher, comments="Sanctioned for corporate bank batch.")
        self.assertEqual(res5["new_status"], "Approved for Payment")

        # Reload and check final audit trail
        doc_final = frappe.get_doc("Employee Reimbursement Claim", voucher)
        self.assertEqual(doc_final.status, "Approved for Payment")
        self.assertTrue(len(doc_final.approval_trail) >= 5, "Must have recorded complete approval trail entries")

        frappe.set_user("Administrator")


def run_full_suite():
    suite = unittest.TestLoader().loadTestsFromTestCase(TestEmployeeReimbursementFullE2E)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result


if __name__ == "__main__":
    frappe.init(site="hrms1.local", sites_path="/home/ashwinkumark_quanti/frappe/my-bench/sites")
    frappe.connect()
    res = run_full_suite()
    frappe.destroy()
    sys.exit(0 if res.wasSuccessful() else 1)
