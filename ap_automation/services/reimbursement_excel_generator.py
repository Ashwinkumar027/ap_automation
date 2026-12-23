# -*- coding: utf-8 -*-
# Copyright (c) 2026, Quantique and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import getdate, flt, cstr, formatdate, nowdate
import openpyxl
from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
from openpyxl.utils import get_column_letter
import io
import zipfile
import json
import re
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Tuple, Union

def generate_reimbursement_excel_bytes(voucher_name: str):
    """
    Generates Excel bytes and standard filename for a single reimbursement claim voucher.
    """
    if not voucher_name:
        frappe.throw("Voucher name is required.")

    doc = frappe.get_doc("Employee Reimbursement Claim", voucher_name)

    # Fetch employee bank details if not present on doc
    emp_id = doc.employee
    emp = frappe.db.get_value("Employee", emp_id, ["employee_name", "bank_name", "bank_ac_no", "ifsc_code", "custom_ifsc_code", "department", "company"], as_dict=True) or {}
    
    emp_name = doc.get("employee_name") or emp.get("employee_name") or emp_id
    id_number = emp_id or ""
    bank_name = doc.get("bank_name") or emp.get("bank_name") or ""
    ac_number = doc.get("bank_account_number") or emp.get("bank_ac_no") or ""
    from ap_automation.services.hrms_hierarchy_service import resolve_employee_ifsc

    ifsc_code = resolve_employee_ifsc(
        doc.get("bank_ifsc_code"),
        emp.get("custom_ifsc_code"),
        emp.get("ifsc_code"),
    )
    name_as_per_bank = emp_name
    company_name = doc.get("company") or emp.get("company") or "Quanticus Software Solutions Private Limited"

    category = doc.get("claim_category") or "General Expense"

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Reimbursement Voucher"
    ws.views.sheetView[0].showGridLines = True

    # Font styles
    font_company_title = Font(name="Calibri", size=14, bold=True, color="1E3A8A")
    font_doc_title = Font(name="Calibri", size=11, bold=True, color="475569")
    font_header_bold = Font(name="Calibri", size=10, bold=True, color="000000")
    font_regular = Font(name="Calibri", size=10, bold=False, color="000000")
    font_notes_bold = Font(name="Calibri", size=9, bold=True, color="000000")
    font_notes = Font(name="Calibri", size=9, bold=False, color="334155")
    
    # Fills
    fill_header = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    fill_section = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    
    # Alignments
    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    align_right = Alignment(horizontal="right", vertical="center", wrap_text=True)
    
    # Borders
    thin_border_side = Side(border_style="thin", color="CBD5E1")
    thin_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)
    thick_bottom = Border(bottom=Side(border_style="medium", color="475569"), left=thin_border_side, right=thin_border_side, top=thin_border_side)

    is_company_line_cat = category in ("General Expense", "Branch Expense & Maintenance")
    max_col = 7 if (category == "Dinner Allowance" or is_company_line_cat) else 6

    # 1. Company Name & Title
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    title_cell = ws.cell(row=1, column=1, value=company_name)
    title_cell.font = font_company_title
    title_cell.alignment = align_center

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    sub_title = ws.cell(row=2, column=1, value=f"REIMBURSEMENT VOUCHER - {category.upper()} (Voucher #{voucher_name})")
    sub_title.font = font_doc_title
    sub_title.alignment = align_center

    curr_row = 4

    # 2. Employee & Bank Meta Grid
    meta_left = [
        ("ID Number", id_number),
        ("Name", emp_name),
        ("Department", emp.get("department") or doc.get("department") or "General"),
        ("Claim Category", category),
        ("Claim Date", formatdate(doc.posting_date, "dd-mm-yyyy") if doc.posting_date else "")
    ]

    meta_right = [
        ("Bank Name", bank_name),
        ("A/C Number", str(ac_number)),
        ("IFSC Code", ifsc_code),
        ("Name as per Bank", name_as_per_bank),
        ("Status", doc.docstatus == 1 and "Approved / Audited" or doc.status or "Submitted")
    ]

    for i in range(max(len(meta_left), len(meta_right))):
        ws.row_dimensions[curr_row].height = 20
        if i < len(meta_left):
            k, v = meta_left[i]
            c1 = ws.cell(row=curr_row, column=1, value=k)
            c1.font = font_header_bold
            c1.fill = fill_header
            c1.border = thin_border
            
            c2 = ws.cell(row=curr_row, column=2, value=v)
            c2.font = font_regular
            c2.border = thin_border
            if max_col >= 6:
                ws.merge_cells(start_row=curr_row, start_column=2, end_row=curr_row, end_column=3)
                ws.cell(row=curr_row, column=3).border = thin_border

        if i < len(meta_right):
            k, v = meta_right[i]
            col_k = 4 if max_col >= 6 else 3
            col_v = 5 if max_col >= 6 else 4
            
            c3 = ws.cell(row=curr_row, column=col_k, value=k)
            c3.font = font_header_bold
            c3.fill = fill_header
            c3.border = thin_border
            
            c4 = ws.cell(row=curr_row, column=col_v, value=v)
            c4.font = font_regular
            c4.border = thin_border
            if max_col >= 6 and col_v < max_col:
                ws.merge_cells(start_row=curr_row, start_column=col_v, end_row=curr_row, end_column=max_col)
                for cx in range(col_v + 1, max_col + 1):
                    ws.cell(row=curr_row, column=cx).border = thin_border

        curr_row += 1

    curr_row += 1

    # 3. Itemized Tables based on Category
    if category == "Client Visit Travel":
        # Table Headers: S.No | Date | Mode of Travel | From -> To | Distance (KM) | Amount (INR)
        headers = ["S.No", "Visit Date", "Mode of Travel", "Route (From -> To)", "Distance (KM)", "Total Leg Amount (INR)"]
        ws.row_dimensions[curr_row].height = 24
        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=curr_row, column=col_idx, value=h)
            cell.font = font_header_bold
            cell.fill = fill_header
            cell.alignment = align_center
            cell.border = thin_border

        curr_row += 1
        start_data_row = curr_row

        legs = doc.get("client_visit_legs") or []
        for idx, leg in enumerate(legs, 1):
            ws.row_dimensions[curr_row].height = 20
            ws.cell(row=curr_row, column=1, value=idx).alignment = align_center
            ws.cell(row=curr_row, column=2, value=formatdate(leg.visit_date, "dd-mm-yyyy") if leg.visit_date else "").alignment = align_center
            mode_val = getattr(leg, 'mode_of_travel', None) or getattr(leg, 'travel_mode', None) or 'Travel'
            ws.cell(row=curr_row, column=3, value=mode_val).alignment = align_center
            ws.cell(row=curr_row, column=4, value=f"{leg.from_location or ''} -> {leg.to_location or ''}").alignment = align_left
            ws.cell(row=curr_row, column=5, value=flt(leg.distance_km or 0.0)).alignment = align_right
            amt_cell = ws.cell(row=curr_row, column=6, value=flt(leg.leg_amount or 0.0) + flt(leg.toll_parking_amount or 0.0))
            amt_cell.alignment = align_right
            amt_cell.number_format = '₹ #,##0.00'

            for c in range(1, 7):
                ws.cell(row=curr_row, column=c).border = thin_border
                ws.cell(row=curr_row, column=c).font = font_regular
            curr_row += 1

        end_data_row = curr_row - 1
        if not legs:
            ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=6)
            ws.cell(row=curr_row, column=1, value="No travel legs recorded").alignment = align_center
            for c in range(1, 7):
                ws.cell(row=curr_row, column=c).border = thin_border
            curr_row += 1
            end_data_row = curr_row - 1

        # Total Row
        ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=5)
        tot_label = ws.cell(row=curr_row, column=1, value="GRAND TOTAL")
        tot_label.font = font_header_bold
        tot_label.alignment = align_center
        tot_amt = ws.cell(row=curr_row, column=6, value=f"=SUM(F{start_data_row}:F{end_data_row})" if legs else flt(doc.total_claim_amount or 0.0))
        tot_amt.font = font_header_bold
        tot_amt.alignment = align_right
        tot_amt.number_format = '₹ #,##0.00'

        for c in range(1, 7):
            ws.cell(row=curr_row, column=c).border = thick_bottom
            ws.cell(row=curr_row, column=c).fill = fill_section

    elif category == "Dinner Allowance":
        headers = ["S.No", "Expense Date", "Swipe Out Time", "Work Summary", "Eligible Amount (INR)", "Claimed (INR)", "Remarks"]
        ws.row_dimensions[curr_row].height = 24
        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=curr_row, column=col_idx, value=h)
            cell.font = font_header_bold
            cell.fill = fill_header
            cell.alignment = align_center
            cell.border = thin_border

        curr_row += 1
        start_data_row = curr_row
        lines = doc.get("expense_lines") or []
        for idx, line in enumerate(lines, 1):
            ws.row_dimensions[curr_row].height = 20
            ws.cell(row=curr_row, column=1, value=idx).alignment = align_center
            ws.cell(row=curr_row, column=2, value=formatdate(line.expense_date, "dd-mm-yyyy") if line.expense_date else "").alignment = align_center
            ws.cell(row=curr_row, column=3, value=str(getattr(line, "out_time", "") or "")).alignment = align_center
            ws.cell(row=curr_row, column=4, value=line.description or "Overtime Dinner").alignment = align_left
            
            c5 = ws.cell(row=curr_row, column=5, value=flt(line.amount or 0.0))
            c5.alignment = align_right
            c5.number_format = '₹ #,##0.00'

            c6 = ws.cell(row=curr_row, column=6, value=flt(line.amount or 0.0))
            c6.alignment = align_right
            c6.number_format = '₹ #,##0.00'

            ws.cell(row=curr_row, column=7, value=line.payment_mode_used or "Auto-calculated").alignment = align_left

            for c in range(1, 8):
                ws.cell(row=curr_row, column=c).border = thin_border
                ws.cell(row=curr_row, column=c).font = font_regular
            curr_row += 1

        end_data_row = curr_row - 1
        if not lines:
            ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=7)
            ws.cell(row=curr_row, column=1, value="No dinner allowance lines").alignment = align_center
            for c in range(1, 8):
                ws.cell(row=curr_row, column=c).border = thin_border
            curr_row += 1
            end_data_row = curr_row - 1

        ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=5)
        tot_label = ws.cell(row=curr_row, column=1, value="GRAND TOTAL")
        tot_label.font = font_header_bold
        tot_label.alignment = align_center
        tot_amt = ws.cell(row=curr_row, column=6, value=f"=SUM(F{start_data_row}:F{end_data_row})" if lines else flt(doc.total_claim_amount or 0.0))
        tot_amt.font = font_header_bold
        tot_amt.alignment = align_right
        tot_amt.number_format = '₹ #,##0.00'

        for c in range(1, 8):
            ws.cell(row=curr_row, column=c).border = thick_bottom
            ws.cell(row=curr_row, column=c).fill = fill_section

    else:
        # General Expense, Branch Expense, Team Lunch, Training, etc.
        if is_company_line_cat:
            headers = ["S.No", "Expense Date", "Company", "Expense Type / Purpose", "Description", "Amount (INR)", "Payment Mode / Remarks"]
        else:
            headers = ["S.No", "Expense Date", "Expense Type / Purpose", "Description", "Amount (INR)", "Payment Mode / Remarks"]
        col_count = len(headers)
        ws.row_dimensions[curr_row].height = 24
        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=curr_row, column=col_idx, value=h)
            cell.font = font_header_bold
            cell.fill = fill_header
            cell.alignment = align_center
            cell.border = thin_border

        curr_row += 1
        start_data_row = curr_row
        lines = doc.get("expense_lines") or []
        by_company = OrderedDict()
        for idx, line in enumerate(lines, 1):
            ws.row_dimensions[curr_row].height = 20
            ws.cell(row=curr_row, column=1, value=idx).alignment = align_center
            ws.cell(row=curr_row, column=2, value=formatdate(line.expense_date, "dd-mm-yyyy") if line.expense_date else "").alignment = align_center
            if is_company_line_cat:
                row_comp = getattr(line, "company", None) or company_name
                ws.cell(row=curr_row, column=3, value=row_comp).alignment = align_left
                purpose_val = (getattr(line, "branch_expense_category", None) if category == "Branch Expense & Maintenance" else None) or getattr(line, "expense_head", None) or line.expense_type or category
                ws.cell(row=curr_row, column=4, value=purpose_val).alignment = align_left
                ws.cell(row=curr_row, column=5, value=line.description or "").alignment = align_left
                c6 = ws.cell(row=curr_row, column=6, value=flt(line.amount or 0.0))
                c6.alignment = align_right
                c6.number_format = '₹ #,##0.00'
                ws.cell(row=curr_row, column=7, value=line.payment_mode_used or "").alignment = align_left

                if row_comp not in by_company:
                    by_company[row_comp] = {"count": 0, "spend": 0.0, "payable": 0.0}
                by_company[row_comp]["count"] += 1
                by_company[row_comp]["spend"] += flt(line.amount or 0.0)
                if not getattr(line, "is_disputed", 0):
                    by_company[row_comp]["payable"] += flt(line.amount or 0.0)
            else:
                ws.cell(row=curr_row, column=3, value=line.expense_type or category).alignment = align_left
                ws.cell(row=curr_row, column=4, value=line.description or "").alignment = align_left
                c5 = ws.cell(row=curr_row, column=5, value=flt(line.amount or 0.0))
                c5.alignment = align_right
                c5.number_format = '₹ #,##0.00'
                ws.cell(row=curr_row, column=6, value=line.payment_mode_used or "").alignment = align_left

            for c in range(1, col_count + 1):
                ws.cell(row=curr_row, column=c).border = thin_border
                ws.cell(row=curr_row, column=c).font = font_regular
            curr_row += 1

        # Include Food Per Diem (if claimed on General / Branch Expense) so Excel Grand Total matches Net Payable
        per_diem_val = flt(getattr(doc, "per_diem_amount", 0.0) or 0.0)
        if per_diem_val > 0 and (getattr(doc, "is_per_diem_claimed", 0) or per_diem_val > 0):
            ws.row_dimensions[curr_row].height = 20
            ws.cell(row=curr_row, column=1, value=len(lines) + 1).alignment = align_center
            ws.cell(row=curr_row, column=2, value=formatdate(doc.posting_date, "dd-mm-yyyy") if doc.posting_date else "").alignment = align_center
            pd_days = getattr(doc, "per_diem_days", None)
            pd_desc = f"Daily Food Per Diem ({pd_days} days)" if pd_days else "Daily Food Per Diem Allowance"
            if is_company_line_cat:
                ws.cell(row=curr_row, column=3, value=company_name).alignment = align_left
                ws.cell(row=curr_row, column=4, value="FOOD PER DIEM").alignment = align_left
                ws.cell(row=curr_row, column=5, value=pd_desc).alignment = align_left
                c6 = ws.cell(row=curr_row, column=6, value=per_diem_val)
                c6.alignment = align_right
                c6.number_format = '₹ #,##0.00'
                ws.cell(row=curr_row, column=7, value="Per Diem Allowance").alignment = align_left

                if company_name not in by_company:
                    by_company[company_name] = {"count": 0, "spend": 0.0, "payable": 0.0}
                by_company[company_name]["count"] += 1
                by_company[company_name]["spend"] += per_diem_val
                by_company[company_name]["payable"] += per_diem_val
            else:
                ws.cell(row=curr_row, column=3, value="FOOD PER DIEM").alignment = align_left
                ws.cell(row=curr_row, column=4, value=pd_desc).alignment = align_left
                c5 = ws.cell(row=curr_row, column=5, value=per_diem_val)
                c5.alignment = align_right
                c5.number_format = '₹ #,##0.00'
                ws.cell(row=curr_row, column=6, value="Per Diem Allowance").alignment = align_left

            for c in range(1, col_count + 1):
                ws.cell(row=curr_row, column=c).border = thin_border
                ws.cell(row=curr_row, column=c).font = font_regular
            curr_row += 1

        end_data_row = curr_row - 1
        if not lines and per_diem_val <= 0:
            ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=col_count)
            ws.cell(row=curr_row, column=1, value="No individual line items recorded").alignment = align_center
            for c in range(1, col_count + 1):
                ws.cell(row=curr_row, column=c).border = thin_border
            curr_row += 1
            end_data_row = curr_row - 1

        amt_col = 6 if is_company_line_cat else 5
        amt_letter = get_column_letter(amt_col)
        ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=amt_col - 1)
        tot_label = ws.cell(row=curr_row, column=1, value="GRAND TOTAL")
        tot_label.font = font_header_bold
        tot_label.alignment = align_center
        tot_amt = ws.cell(row=curr_row, column=amt_col, value=f"=SUM({amt_letter}{start_data_row}:{amt_letter}{end_data_row})" if (lines or per_diem_val > 0) else flt(doc.net_payable_amount or doc.total_claim_amount or 0.0))
        tot_amt.font = font_header_bold
        tot_amt.alignment = align_right
        tot_amt.number_format = '₹ #,##0.00'

        for c in range(1, col_count + 1):
            ws.cell(row=curr_row, column=c).border = thick_bottom
            ws.cell(row=curr_row, column=c).fill = fill_section

        if is_company_line_cat and by_company:
            curr_row += 2
            ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=5)
            sec_hdr = ws.cell(row=curr_row, column=1, value="COMPANY-WISE SPEND BREAKDOWN")
            sec_hdr.font = font_header_bold
            sec_hdr.fill = fill_section
            sec_hdr.alignment = align_left
            for c in range(1, 6):
                ws.cell(row=curr_row, column=c).border = thin_border
                ws.cell(row=curr_row, column=c).fill = fill_section
            curr_row += 1

            sum_headers = ["Company", "Bills Count", "Total Spend (INR)", "Net Payable (INR)"]
            ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=2)
            ws.cell(row=curr_row, column=1, value=sum_headers[0]).font = font_header_bold
            ws.cell(row=curr_row, column=1).fill = fill_header
            ws.cell(row=curr_row, column=1).alignment = align_left
            for idx_s, sh in enumerate(sum_headers[1:], start=3):
                sc = ws.cell(row=curr_row, column=idx_s, value=sh)
                sc.font = font_header_bold
                sc.fill = fill_header
                sc.alignment = align_center if idx_s == 3 else align_right
            for c in range(1, 6):
                ws.cell(row=curr_row, column=c).border = thin_border
            curr_row += 1

            ov_count = 0
            ov_spend = 0.0
            ov_payable = 0.0
            for comp_key, comp_vals in by_company.items():
                ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=2)
                ws.cell(row=curr_row, column=1, value=comp_key).alignment = align_left
                ws.cell(row=curr_row, column=3, value=comp_vals["count"]).alignment = align_center
                c_sp = ws.cell(row=curr_row, column=4, value=flt(comp_vals["spend"]))
                c_sp.alignment = align_right
                c_sp.number_format = '₹ #,##0.00'
                c_np = ws.cell(row=curr_row, column=5, value=flt(comp_vals["payable"]))
                c_np.alignment = align_right
                c_np.number_format = '₹ #,##0.00'
                for c in range(1, 6):
                    ws.cell(row=curr_row, column=c).border = thin_border
                    ws.cell(row=curr_row, column=c).font = font_regular
                ov_count += comp_vals["count"]
                ov_spend += comp_vals["spend"]
                ov_payable += comp_vals["payable"]
                curr_row += 1

            ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=2)
            ws.cell(row=curr_row, column=1, value="OVERALL TOTAL").alignment = align_left
            ws.cell(row=curr_row, column=3, value=ov_count).alignment = align_center
            c_osp = ws.cell(row=curr_row, column=4, value=flt(ov_spend))
            c_osp.alignment = align_right
            c_osp.number_format = '₹ #,##0.00'
            c_onp = ws.cell(row=curr_row, column=5, value=flt(ov_payable))
            c_onp.alignment = align_right
            c_onp.number_format = '₹ #,##0.00'
            for c in range(1, 6):
                ws.cell(row=curr_row, column=c).border = thick_bottom
                ws.cell(row=curr_row, column=c).fill = fill_section
                ws.cell(row=curr_row, column=c).font = font_header_bold

    curr_row += 2

    # 4. Important Notes
    ws.cell(row=curr_row, column=1, value="Important Notes:").font = font_notes_bold
    curr_row += 1

    notes = [
        "• This voucher is electronically generated from Quanticus AP Automation Accounts Audit Workstation.",
        "• Disbursal will be credited directly to the employee registered bank account above.",
        "• All original invoices and attached proofs have been audited and archived digitally.",
        "• Strict verification of IFSC code and Bank Account Number has been performed."
    ]

    for note in notes:
        ws.cell(row=curr_row, column=1, value=note).font = font_notes
        curr_row += 1

    # Set Column Widths
    ws.column_dimensions['A'].width = 8
    ws.column_dimensions['B'].width = 16
    ws.column_dimensions['C'].width = 24
    ws.column_dimensions['D'].width = 30
    ws.column_dimensions['E'].width = 18
    ws.column_dimensions['F'].width = 22
    if category == "Dinner Allowance":
        ws.column_dimensions['G'].width = 24

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"Reimbursement_Voucher_{voucher_name}_{category.replace(' ', '_')}.xlsx"
    return filename, output.getvalue()


def _parse_claim_names_list(claim_names: Any) -> List[str]:
    """
    Robust claim names parser that cleanly handles:
    - Lists of strings or integers
    - JSON-encoded arrays
    - Comma-separated strings
    - Nested JSON lists
    """
    if not claim_names:
        return []
    
    if isinstance(claim_names, (list, tuple, set)):
        result = []
        for item in claim_names:
            if isinstance(item, str) and (item.startswith("[") or item.startswith("{")):
                try:
                    parsed = json.loads(item)
                    if isinstance(parsed, list):
                        result.extend([str(x).strip() for x in parsed if x])
                        continue
                except Exception:
                    pass
            if item:
                result.append(str(item).strip())
        return [r for r in result if r]

    if isinstance(claim_names, str):
        claim_names = claim_names.strip()
        if claim_names.startswith("[") and claim_names.endswith("]"):
            try:
                parsed = json.loads(claim_names)
                if isinstance(parsed, list):
                    return [str(x).strip() for x in parsed if x]
            except Exception:
                pass
        
        # Regex split on comma, quotes, brackets
        parts = re.split(r'[,\s"\[\]]+', claim_names)
        return [p.strip() for p in parts if p.strip()]

    return [str(claim_names).strip()]


def generate_consolidated_employee_excel_bytes(claim_names: Any, employee_name: Optional[str] = None, is_batch: bool = False, batch_name: Optional[str] = None) -> Tuple[str, bytes]:
    """
    Generates a consolidated Excel workbook containing all itemized lines across all selected claims.
    
    Modes:
    1. Full Batch Export (is_batch=True or batch_name provided or employee_name starts with 'Full_Batch_' or multiple employees):
       - Sheet 1 ('Itemized Batch Expenses'): Full 13-column itemized breakdown identifying EVERY employee and their bank details on each row.
       - Sheet 2 ('Bank Payout Summary'): Dedicated bank upload/disbursal summary grouped per employee with total payout amounts.
    2. Single Employee Consolidated Export:
       - Single consolidated worksheet with employee header and all vouchers/expense lines.
    """
    raw_claims = _parse_claim_names_list(claim_names)
    if not raw_claims:
        frappe.throw("No claims found to generate consolidated Excel.")

    # Load all docs
    docs = []
    for c_name in raw_claims:
        if not c_name:
            continue
        try:
            d = frappe.get_doc("Employee Reimbursement Claim", c_name)
            docs.append(d)
        except Exception as e:
            frappe.log_error(f"Error loading claim {c_name} for consolidated Excel: {e}")

    if not docs:
        frappe.throw("None of the specified claims could be loaded.")

    first_doc = docs[0]
    
    # Check if this is a multi-employee batch
    distinct_emps = list(OrderedDict.fromkeys([d.employee for d in docs if d.employee]))
    is_multi_employee_batch = is_batch or bool(batch_name) or (employee_name and employee_name.startswith("Full_Batch_")) or (len(distinct_emps) > 1)

    # Global company legal entity
    company_name = first_doc.get("company")
    if not company_name and first_doc.employee:
        company_name = frappe.db.get_value("Employee", first_doc.employee, "company")
    company_name = company_name or "Quanticus Software Solutions Private Limited"

    wb = openpyxl.Workbook()
    
    # Styles
    font_company_title = Font(name="Calibri", size=14, bold=True, color="1E3A8A")
    font_doc_title = Font(name="Calibri", size=11, bold=True, color="475569")
    font_header_bold = Font(name="Calibri", size=10, bold=True, color="000000")
    font_regular = Font(name="Calibri", size=10, bold=False, color="000000")
    font_notes_bold = Font(name="Calibri", size=9, bold=True, color="000000")
    font_notes = Font(name="Calibri", size=9, bold=False, color="334155")
    
    fill_header = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    fill_section = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
    fill_accent = PatternFill(start_color="E0E7FF", end_color="E0E7FF", fill_type="solid")
    fill_highlight = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

    align_center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    align_left = Alignment(horizontal="left", vertical="center", wrap_text=True)
    align_right = Alignment(horizontal="right", vertical="center", wrap_text=True)

    thin_border_side = Side(border_style="thin", color="CBD5E1")
    thin_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)
    thick_bottom = Border(bottom=Side(border_style="medium", color="475569"), left=thin_border_side, right=thin_border_side, top=thin_border_side)

    # Pre-fetch all employee info for fast mapping
    emp_map = {}
    for emp_id in distinct_emps:
        info = frappe.db.get_value("Employee", emp_id, ["employee_name", "bank_name", "bank_ac_no", "ifsc_code", "custom_ifsc_code", "department", "company"], as_dict=True) or {}
        emp_map[emp_id] = info

    # Flatten all line items across all vouchers
    all_lines = []
    global_sno = 1

    for doc in docs:
        v_no = doc.name
        cat = doc.get("claim_category") or "General Expense"
        doc_emp_id = doc.employee
        emp_info = emp_map.get(doc_emp_id, {})
        
        from ap_automation.services.hrms_hierarchy_service import resolve_employee_ifsc

        doc_emp_name = doc.get("employee_name") or emp_info.get("employee_name") or doc_emp_id
        doc_bank_name = doc.get("bank_name") or emp_info.get("bank_name") or ""
        doc_ac_no = str(doc.get("bank_account_number") or emp_info.get("bank_ac_no") or "").strip()
        doc_ifsc = resolve_employee_ifsc(
            doc.get("bank_ifsc_code"),
            emp_info.get("custom_ifsc_code"),
            emp_info.get("ifsc_code"),
        )
        doc_company = doc.get("company") or emp_info.get("company") or company_name

        if cat == "Client Visit Travel":
            legs = doc.get("client_visit_legs") or []
            if legs:
                for leg in legs:
                    dt_str = formatdate(leg.visit_date, "dd-mm-yyyy") if leg.visit_date else ""
                    mode = getattr(leg, 'mode_of_travel', None) or getattr(leg, 'travel_mode', None) or 'Travel'
                    from_loc = getattr(leg, 'from_location', '') or ''
                    to_loc = getattr(leg, 'to_location', '') or ''
                    dist = getattr(leg, 'distance_km', 0) or 0
                    desc = f"{mode}: {from_loc} -> {to_loc} ({dist} km)"
                    amt = flt(leg.leg_amount or 0.0) + flt(leg.toll_parking_amount or 0.0)
                    rem = f"Mileage + Tolls | {leg.client_name or ''}"
                    all_lines.append({
                        "sno": global_sno,
                        "voucher": v_no,
                        "emp_id": doc_emp_id,
                        "emp_name": doc_emp_name,
                        "bank_name": doc_bank_name,
                        "bank_ac_no": doc_ac_no,
                        "ifsc_code": doc_ifsc,
                        "category": cat,
                        "date": dt_str,
                        "desc": desc,
                        "amount": amt,
                        "remarks": rem,
                        "company": doc_company
                    })
                    global_sno += 1
                # Include Food Per Diem row if claimed on Client Visit Travel
                if getattr(doc, "is_per_diem_claimed", 0) and flt(getattr(doc, "per_diem_amount", 0.0)) > 0:
                    pd_days = int(getattr(doc, "per_diem_days", 0) or 0)
                    pd_desc = f"Daily Food Per Diem ({pd_days} days)" if pd_days else "Daily Food Per Diem Allowance"
                    pd_rem = getattr(doc, "per_diem_meals_note", None) or "Per Diem Allowance"
                    all_lines.append({
                        "sno": global_sno,
                        "voucher": v_no,
                        "emp_id": doc_emp_id,
                        "emp_name": doc_emp_name,
                        "bank_name": doc_bank_name,
                        "bank_ac_no": doc_ac_no,
                        "ifsc_code": doc_ifsc,
                        "category": "FOOD PER DIEM",
                        "date": formatdate(doc.posting_date, "dd-mm-yyyy") if doc.posting_date else "",
                        "desc": pd_desc,
                        "amount": flt(doc.per_diem_amount),
                        "remarks": pd_rem,
                        "company": doc_company
                    })
                    global_sno += 1
            else:
                all_lines.append({
                    "sno": global_sno,
                    "voucher": v_no,
                    "emp_id": doc_emp_id,
                    "emp_name": doc_emp_name,
                    "bank_name": doc_bank_name,
                    "bank_ac_no": doc_ac_no,
                    "ifsc_code": doc_ifsc,
                    "category": cat,
                    "date": formatdate(doc.posting_date, "dd-mm-yyyy") if doc.posting_date else "",
                    "desc": f"Client Travel: {doc.client_name or ''}",
                    "amount": flt(doc.total_claim_amount or 0.0),
                    "remarks": getattr(doc, "claim_remarks", None) or getattr(doc, "remarks", None) or getattr(doc, "purpose_or_remarks", None) or "",
                    "company": doc_company
                })
                global_sno += 1
        else:
            lines = doc.get("expense_lines") or []
            if lines:
                for line in lines:
                    dt_str = formatdate(line.expense_date, "dd-mm-yyyy") if line.expense_date else ""
                    desc = line.description or line.expense_type or "Expense"
                    amt = flt(line.amount or 0.0)
                    rem = line.payment_mode_used or ""
                    if getattr(line, "out_time", None):
                        rem += f" (Out: {line.out_time})"
                    all_lines.append({
                        "sno": global_sno,
                        "voucher": v_no,
                        "emp_id": doc_emp_id,
                        "emp_name": doc_emp_name,
                        "bank_name": doc_bank_name,
                        "bank_ac_no": doc_ac_no,
                        "ifsc_code": doc_ifsc,
                        "category": cat,
                        "date": dt_str,
                        "desc": desc,
                        "amount": amt,
                        "remarks": rem,
                        "company": doc_company
                    })
                    global_sno += 1
                # Include Food Per Diem row if claimed alongside Expense Lines so Consolidated & Full Batch totals match Sanctioned Total
                if getattr(doc, "is_per_diem_claimed", 0) and flt(getattr(doc, "per_diem_amount", 0.0)) > 0:
                    pd_days = int(getattr(doc, "per_diem_days", 0) or 0)
                    pd_desc = f"Daily Food Per Diem ({pd_days} days)" if pd_days else "Daily Food Per Diem Allowance"
                    pd_rem = getattr(doc, "per_diem_meals_note", None) or "Per Diem Allowance"
                    all_lines.append({
                        "sno": global_sno,
                        "voucher": v_no,
                        "emp_id": doc_emp_id,
                        "emp_name": doc_emp_name,
                        "bank_name": doc_bank_name,
                        "bank_ac_no": doc_ac_no,
                        "ifsc_code": doc_ifsc,
                        "category": "FOOD PER DIEM",
                        "date": formatdate(doc.posting_date, "dd-mm-yyyy") if doc.posting_date else "",
                        "desc": pd_desc,
                        "amount": flt(doc.per_diem_amount),
                        "remarks": pd_rem,
                        "company": doc_company
                    })
                    global_sno += 1
            else:
                is_pd_only = bool(getattr(doc, "is_per_diem_claimed", 0) and flt(getattr(doc, "per_diem_amount", 0.0)) > 0)
                pd_days = int(getattr(doc, "per_diem_days", 0) or 0)
                all_lines.append({
                    "sno": global_sno,
                    "voucher": v_no,
                    "emp_id": doc_emp_id,
                    "emp_name": doc_emp_name,
                    "bank_name": doc_bank_name,
                    "bank_ac_no": doc_ac_no,
                    "ifsc_code": doc_ifsc,
                    "category": "FOOD PER DIEM" if is_pd_only else cat,
                    "date": formatdate(doc.posting_date, "dd-mm-yyyy") if doc.posting_date else "",
                    "desc": (f"Daily Food Per Diem ({pd_days} days)" if pd_days else "Daily Food Per Diem Allowance") if is_pd_only else cat,
                    "amount": flt(doc.total_claim_amount or 0.0),
                    "remarks": (getattr(doc, "per_diem_meals_note", None) or "Per Diem Allowance") if is_pd_only else (getattr(doc, "claim_remarks", None) or getattr(doc, "remarks", None) or getattr(doc, "purpose_or_remarks", None) or ""),
                    "company": doc_company
                })
                global_sno += 1

    total_batch_sum = sum(l["amount"] for l in all_lines)

    # ---------------------------------------------------------
    # CASE 1: MULTI-EMPLOYEE BATCH CONSOLIDATED EXCEL
    # ---------------------------------------------------------
    if is_multi_employee_batch:
        batch_label = batch_name or (employee_name.replace("Full_Batch_", "") if employee_name and employee_name.startswith("Full_Batch_") else "Weekly Batch")
        
        # TAB 1: Itemized Batch Expenses
        ws1 = wb.active
        ws1.title = "Itemized Batch Expenses"
        ws1.views.sheetView[0].showGridLines = True
        max_col1 = 13

        # Title
        ws1.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col1)
        t1 = ws1.cell(row=1, column=1, value=company_name)
        t1.font = font_company_title
        t1.alignment = align_center

        ws1.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col1)
        sub1 = ws1.cell(row=2, column=1, value=f"WEEKLY ACCOUNTS AUDIT - FULL BATCH ITEMIZE VOUCHER ({batch_label} - {len(docs)} Claims across {len(distinct_emps)} Employees)")
        sub1.font = font_doc_title
        sub1.alignment = align_center

        curr_row = 4
        
        # Batch Summary Metadata Box
        meta_left = [
            ("Batch Reference", batch_label),
            ("Total Claims Count", f"{len(docs)} Vouchers"),
            ("Total Employees Count", f"{len(distinct_emps)} Employees"),
            ("Export Date", formatdate(nowdate(), "dd-mm-yyyy"))
        ]
        meta_right = [
            ("Total Batch Amount", f"₹ {total_batch_sum:,.2f}"),
            ("Batch Audit Status", "Verified / Audited for Payment"),
            ("Disbursal Mode", "Direct Bank Transfer (NEFT / RTGS / IMPS)"),
            ("Company Legal Entity", company_name)
        ]

        for i in range(max(len(meta_left), len(meta_right))):
            ws1.row_dimensions[curr_row].height = 20
            if i < len(meta_left):
                k, v = meta_left[i]
                c1 = ws1.cell(row=curr_row, column=1, value=k)
                c1.font = font_header_bold
                c1.fill = fill_header
                c1.border = thin_border

                ws1.merge_cells(start_row=curr_row, start_column=2, end_row=curr_row, end_column=5)
                c2 = ws1.cell(row=curr_row, column=2, value=v)
                c2.font = font_regular
                c2.border = thin_border
                for cx in range(3, 6):
                    ws1.cell(row=curr_row, column=cx).border = thin_border

            if i < len(meta_right):
                k, v = meta_right[i]
                c3 = ws1.cell(row=curr_row, column=6, value=k)
                c3.font = font_header_bold
                c3.fill = fill_header
                c3.border = thin_border

                ws1.merge_cells(start_row=curr_row, start_column=7, end_row=curr_row, end_column=max_col1)
                c4 = ws1.cell(row=curr_row, column=7, value=v)
                c4.font = font_regular
                c4.border = thin_border
                for cx in range(8, max_col1 + 1):
                    ws1.cell(row=curr_row, column=cx).border = thin_border

            curr_row += 1

        curr_row += 1

        # Table Header (13 Columns)
        headers1 = [
            "S.No", "Voucher #", "Employee ID", "Employee Name", "Bank Name", 
            "Bank A/C Number", "IFSC Code", "Category", "Expense Date", 
            "Description / Purpose", "Amount (INR)", "Payment Mode / Remarks", "Company Legal Entity"
        ]
        ws1.row_dimensions[curr_row].height = 26
        for c_idx, h_text in enumerate(headers1, 1):
            cell = ws1.cell(row=curr_row, column=c_idx, value=h_text)
            cell.font = font_header_bold
            cell.fill = fill_header
            cell.alignment = align_center
            cell.border = thin_border

        curr_row += 1
        row_data_start = curr_row

        for line in all_lines:
            ws1.row_dimensions[curr_row].height = 20
            ws1.cell(row=curr_row, column=1, value=line["sno"]).alignment = align_center
            
            v_cell = ws1.cell(row=curr_row, column=2, value=line["voucher"])
            v_cell.alignment = align_center
            v_cell.font = Font(name="Calibri", size=10, bold=True, color="2563EB")

            ws1.cell(row=curr_row, column=3, value=line["emp_id"]).alignment = align_center
            ws1.cell(row=curr_row, column=4, value=line["emp_name"]).alignment = align_left
            ws1.cell(row=curr_row, column=5, value=line["bank_name"]).alignment = align_center
            
            ac_c = ws1.cell(row=curr_row, column=6, value=str(line["bank_ac_no"]))
            ac_c.alignment = align_center
            ac_c.number_format = '@'

            ws1.cell(row=curr_row, column=7, value=line["ifsc_code"]).alignment = align_center
            ws1.cell(row=curr_row, column=8, value=line["category"]).alignment = align_center
            ws1.cell(row=curr_row, column=9, value=line["date"]).alignment = align_center
            ws1.cell(row=curr_row, column=10, value=line["desc"]).alignment = align_left

            amt_cell = ws1.cell(row=curr_row, column=11, value=line["amount"])
            amt_cell.alignment = align_right
            amt_cell.number_format = '₹ #,##0.00'

            ws1.cell(row=curr_row, column=12, value=line["remarks"]).alignment = align_left
            ws1.cell(row=curr_row, column=13, value=line["company"]).alignment = align_center

            for c_idx in range(1, max_col1 + 1):
                ws1.cell(row=curr_row, column=c_idx).border = thin_border
                if c_idx != 2:
                    ws1.cell(row=curr_row, column=c_idx).font = font_regular

            curr_row += 1

        row_data_end = curr_row - 1

        # Grand Total Row
        ws1.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=10)
        tot_lbl = ws1.cell(row=curr_row, column=1, value=f"GRAND TOTAL ({len(all_lines)} Rows Across {len(docs)} Vouchers for {len(distinct_emps)} Employees)")
        tot_lbl.font = font_header_bold
        tot_lbl.alignment = align_center

        tot_amt_c = ws1.cell(row=curr_row, column=11, value=f"=SUM(K{row_data_start}:K{row_data_end})")
        tot_amt_c.font = font_header_bold
        tot_amt_c.alignment = align_right
        tot_amt_c.number_format = '₹ #,##0.00'

        for c_idx in range(1, max_col1 + 1):
            ws1.cell(row=curr_row, column=c_idx).border = thick_bottom
            ws1.cell(row=curr_row, column=c_idx).fill = fill_section

        curr_row += 2

        # Notes Footer
        ws1.cell(row=curr_row, column=1, value="Important Accounts & Disbursal Notes:").font = font_notes_bold
        curr_row += 1
        notes = [
            "• Consolidated batch report generated from Quanticus AP Automation Accounts Audit Workstation.",
            "• Payments will strictly be released to each employee's verified registered bank account (Third-party payments prohibited).",
            "• All attached invoices, tax bills, and digital audit proofs are archived and verified in the system.",
            "• Accounts team must cross-check the Account Number and IFSC Code before initiating bank batch release."
        ]
        for n in notes:
            ws1.cell(row=curr_row, column=1, value=n).font = font_notes
            curr_row += 1

        # Column widths for Sheet 1
        ws1.column_dimensions['A'].width = 8   # S.No
        ws1.column_dimensions['B'].width = 20  # Voucher #
        ws1.column_dimensions['C'].width = 14  # Emp ID
        ws1.column_dimensions['D'].width = 24  # Emp Name
        ws1.column_dimensions['E'].width = 18  # Bank Name
        ws1.column_dimensions['F'].width = 20  # A/C No
        ws1.column_dimensions['G'].width = 15  # IFSC
        ws1.column_dimensions['H'].width = 20  # Category
        ws1.column_dimensions['I'].width = 14  # Date
        ws1.column_dimensions['J'].width = 40  # Description
        ws1.column_dimensions['K'].width = 18  # Amount
        ws1.column_dimensions['L'].width = 28  # Remarks
        ws1.column_dimensions['M'].width = 32  # Company

        # ---------------------------------------------------------
        # TAB 2: Bank Payout Summary (Grouped by Employee)
        # ---------------------------------------------------------
        ws2 = wb.create_sheet(title="Bank Payout Summary")
        ws2.views.sheetView[0].showGridLines = True
        max_col2 = 8

        # Title
        ws2.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col2)
        t2 = ws2.cell(row=1, column=1, value=company_name)
        t2.font = font_company_title
        t2.alignment = align_center

        ws2.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col2)
        sub2 = ws2.cell(row=2, column=1, value=f"EMPLOYEE BANK DISBURSAL & PAYOUT SUMMARY - {batch_label}")
        sub2.font = font_doc_title
        sub2.alignment = align_center

        s2_row = 4
        # Metadata
        ws2.merge_cells(start_row=s2_row, start_column=1, end_row=s2_row, end_column=2)
        ws2.cell(row=s2_row, column=1, value="Batch Reference").font = font_header_bold
        ws2.cell(row=s2_row, column=1).fill = fill_header
        ws2.cell(row=s2_row, column=1).border = thin_border
        ws2.cell(row=s2_row, column=2).border = thin_border

        ws2.merge_cells(start_row=s2_row, start_column=3, end_row=s2_row, end_column=4)
        ws2.cell(row=s2_row, column=3, value=batch_label).font = font_regular
        ws2.cell(row=s2_row, column=3).border = thin_border
        ws2.cell(row=s2_row, column=4).border = thin_border

        ws2.merge_cells(start_row=s2_row, start_column=5, end_row=s2_row, end_column=6)
        ws2.cell(row=s2_row, column=5, value="Total Payout Amount").font = font_header_bold
        ws2.cell(row=s2_row, column=5).fill = fill_header
        ws2.cell(row=s2_row, column=5).border = thin_border
        ws2.cell(row=s2_row, column=6).border = thin_border

        ws2.merge_cells(start_row=s2_row, start_column=7, end_row=s2_row, end_column=8)
        c_tot = ws2.cell(row=s2_row, column=7, value=f"₹ {total_batch_sum:,.2f}")
        c_tot.font = font_header_bold
        c_tot.border = thin_border
        ws2.cell(row=s2_row, column=8).border = thin_border

        s2_row += 2

        # Summary Table Headers
        headers2 = [
            "S.No", "Employee ID", "Employee Name / Beneficiary", "Bank Name", 
            "Bank Account Number", "IFSC Code", "Vouchers Count", "Total Payout Amount (INR)"
        ]
        ws2.row_dimensions[s2_row].height = 26
        for c_idx, h_text in enumerate(headers2, 1):
            cell = ws2.cell(row=s2_row, column=c_idx, value=h_text)
            cell.font = font_header_bold
            cell.fill = fill_accent
            cell.alignment = align_center
            cell.border = thin_border

        s2_row += 1
        s2_data_start = s2_row

        # Group lines by Employee
        emp_summary = OrderedDict()
        for l in all_lines:
            e_key = l["emp_id"]
            if e_key not in emp_summary:
                emp_summary[e_key] = {
                    "emp_id": e_key,
                    "emp_name": l["emp_name"],
                    "bank_name": l["bank_name"],
                    "bank_ac_no": l["bank_ac_no"],
                    "ifsc_code": l["ifsc_code"],
                    "vouchers": set(),
                    "total_amount": 0.0
                }
            emp_summary[e_key]["vouchers"].add(l["voucher"])
            emp_summary[e_key]["total_amount"] += flt(l["amount"])

        emp_sno = 1
        for e_id, s_data in emp_summary.items():
            ws2.row_dimensions[s2_row].height = 20
            ws2.cell(row=s2_row, column=1, value=emp_sno).alignment = align_center
            ws2.cell(row=s2_row, column=2, value=s_data["emp_id"]).alignment = align_center
            ws2.cell(row=s2_row, column=3, value=s_data["emp_name"]).alignment = align_left
            ws2.cell(row=s2_row, column=4, value=s_data["bank_name"]).alignment = align_center
            
            ac_cell2 = ws2.cell(row=s2_row, column=5, value=str(s_data["bank_ac_no"]))
            ac_cell2.alignment = align_center
            ac_cell2.number_format = '@'

            ws2.cell(row=s2_row, column=6, value=s_data["ifsc_code"]).alignment = align_center
            ws2.cell(row=s2_row, column=7, value=len(s_data["vouchers"])).alignment = align_center

            payout_cell = ws2.cell(row=s2_row, column=8, value=s_data["total_amount"])
            payout_cell.alignment = align_right
            payout_cell.font = Font(name="Calibri", size=10, bold=True, color="047857")
            payout_cell.number_format = '₹ #,##0.00'

            for c_idx in range(1, max_col2 + 1):
                ws2.cell(row=s2_row, column=c_idx).border = thin_border
                if c_idx != 8:
                    ws2.cell(row=s2_row, column=c_idx).font = font_regular

            s2_row += 1
            emp_sno += 1

        s2_data_end = s2_row - 1

        # Summary Total Row
        ws2.merge_cells(start_row=s2_row, start_column=1, end_row=s2_row, end_column=6)
        tot_s2 = ws2.cell(row=s2_row, column=1, value=f"TOTAL DISBURSAL ({len(emp_summary)} Employees)")
        tot_s2.font = font_header_bold
        tot_s2.alignment = align_center

        v_tot = ws2.cell(row=s2_row, column=7, value=f"=SUM(G{s2_data_start}:G{s2_data_end})")
        v_tot.font = font_header_bold
        v_tot.alignment = align_center

        amt_tot = ws2.cell(row=s2_row, column=8, value=f"=SUM(H{s2_data_start}:H{s2_data_end})")
        amt_tot.font = font_header_bold
        amt_tot.alignment = align_right
        amt_tot.number_format = '₹ #,##0.00'

        for c_idx in range(1, max_col2 + 1):
            ws2.cell(row=s2_row, column=c_idx).border = thick_bottom
            ws2.cell(row=s2_row, column=c_idx).fill = fill_section

        s2_row += 3

        # Disbursal Sign-off Box
        ws2.cell(row=s2_row, column=1, value="Prepared By (Accounts Exe)").font = font_notes_bold
        ws2.cell(row=s2_row, column=4, value="Audited By (Accounts Mgr)").font = font_notes_bold
        ws2.cell(row=s2_row, column=7, value="Approved for Disbursal (Finance Dir)").font = font_notes_bold

        # Column widths for Sheet 2
        ws2.column_dimensions['A'].width = 8   # S.No
        ws2.column_dimensions['B'].width = 16  # Emp ID
        ws2.column_dimensions['C'].width = 28  # Emp Name
        ws2.column_dimensions['D'].width = 20  # Bank Name
        ws2.column_dimensions['E'].width = 24  # Bank A/C
        ws2.column_dimensions['F'].width = 16  # IFSC
        ws2.column_dimensions['G'].width = 16  # Total Vouchers
        ws2.column_dimensions['H'].width = 24  # Total Payout

        output = io.BytesIO()
        wb.save(output)
        output.seek(0)

        filename = f"Consolidated_Batch_Reimbursements_{batch_label}.xlsx"
        return filename, output.getvalue()

    # ---------------------------------------------------------
    # CASE 2: SINGLE EMPLOYEE CONSOLIDATED EXCEL
    # ---------------------------------------------------------
    ws = wb.active
    ws.title = "Consolidated Claims"
    ws.views.sheetView[0].showGridLines = True
    max_col = 8

    # Title
    emp_info = emp_map.get(first_doc.employee, {})
    single_emp_name = employee_name or first_doc.get("employee_name") or emp_info.get("employee_name") or first_doc.employee
    single_id = first_doc.employee or ""
    single_bank = first_doc.get("bank_name") or emp_info.get("bank_name") or ""
    single_ac = str(first_doc.get("bank_account_number") or emp_info.get("bank_ac_no") or "")
    from ap_automation.services.hrms_hierarchy_service import resolve_employee_ifsc

    single_ifsc = resolve_employee_ifsc(
        first_doc.get("bank_ifsc_code"),
        emp_info.get("custom_ifsc_code"),
        emp_info.get("ifsc_code"),
    )

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    t = ws.cell(row=1, column=1, value=company_name)
    t.font = font_company_title
    t.alignment = align_center

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    sub = ws.cell(row=2, column=1, value=f"CONSOLIDATED EMPLOYEE REIMBURSEMENT VOUCHER - {single_emp_name.upper()} ({len(docs)} Claims)")
    sub.font = font_doc_title
    sub.alignment = align_center

    curr_row = 4

    meta_left = [
        ("Employee ID", single_id),
        ("Employee Name", single_emp_name),
        ("Department", emp_info.get("department") or first_doc.get("department") or "General"),
        ("Total Claims Count", f"{len(docs)} Vouchers"),
        ("Export Date", formatdate(nowdate(), "dd-mm-yyyy"))
    ]

    meta_right = [
        ("Bank Name", single_bank),
        ("A/C Number", single_ac),
        ("IFSC Code", single_ifsc),
        ("Name as per Bank", single_emp_name),
        ("Batch Status", "Verified / Audited for Payment")
    ]

    for i in range(max(len(meta_left), len(meta_right))):
        ws.row_dimensions[curr_row].height = 20
        if i < len(meta_left):
            k, v = meta_left[i]
            c1 = ws.cell(row=curr_row, column=1, value=k)
            c1.font = font_header_bold
            c1.fill = fill_header
            c1.border = thin_border

            ws.merge_cells(start_row=curr_row, start_column=2, end_row=curr_row, end_column=4)
            c2 = ws.cell(row=curr_row, column=2, value=v)
            c2.font = font_regular
            c2.border = thin_border
            ws.cell(row=curr_row, column=3).border = thin_border
            ws.cell(row=curr_row, column=4).border = thin_border

        if i < len(meta_right):
            k, v = meta_right[i]
            c3 = ws.cell(row=curr_row, column=5, value=k)
            c3.font = font_header_bold
            c3.fill = fill_header
            c3.border = thin_border

            ws.merge_cells(start_row=curr_row, start_column=6, end_row=curr_row, end_column=max_col)
            c4 = ws.cell(row=curr_row, column=6, value=v)
            c4.font = font_regular
            c4.border = thin_border
            for col_x in range(7, max_col + 1):
                ws.cell(row=curr_row, column=col_x).border = thin_border

        curr_row += 1

    curr_row += 1

    # Table Header
    headers = ["S.No", "Voucher #", "Category", "Expense Date", "Description / Purpose", "Amount (INR)", "Payment Mode / Remarks", "Company Legal Entity"]
    ws.row_dimensions[curr_row].height = 26
    for col_idx, h_text in enumerate(headers, 1):
        cell = ws.cell(row=curr_row, column=col_idx, value=h_text)
        cell.font = font_header_bold
        cell.fill = fill_header
        cell.alignment = align_center
        cell.border = thin_border

    curr_row += 1
    row_data_start = curr_row

    for line in all_lines:
        ws.row_dimensions[curr_row].height = 20
        ws.cell(row=curr_row, column=1, value=line["sno"]).alignment = align_center

        v_cell = ws.cell(row=curr_row, column=2, value=line["voucher"])
        v_cell.alignment = align_center
        v_cell.font = Font(name="Calibri", size=10, bold=True, color="2563EB")

        ws.cell(row=curr_row, column=3, value=line["category"]).alignment = align_center
        ws.cell(row=curr_row, column=4, value=line["date"]).alignment = align_center
        ws.cell(row=curr_row, column=5, value=line["desc"]).alignment = align_left

        amt_cell = ws.cell(row=curr_row, column=6, value=line["amount"])
        amt_cell.alignment = align_right
        amt_cell.number_format = '₹ #,##0.00'

        ws.cell(row=curr_row, column=7, value=line["remarks"]).alignment = align_left
        ws.cell(row=curr_row, column=8, value=line["company"]).alignment = align_center

        for c_idx in range(1, max_col + 1):
            ws.cell(row=curr_row, column=c_idx).border = thin_border
            if c_idx != 2:
                ws.cell(row=curr_row, column=c_idx).font = font_regular

        curr_row += 1

    row_data_end = curr_row - 1

    # Total Row
    ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=5)
    total_label = ws.cell(row=curr_row, column=1, value=f"GRAND TOTAL ({len(all_lines)} Rows Across {len(docs)} Vouchers)")
    total_label.font = font_header_bold
    total_label.alignment = align_center

    total_amt_cell = ws.cell(row=curr_row, column=6, value=f"=SUM(F{row_data_start}:F{row_data_end})")
    total_amt_cell.font = font_header_bold
    total_amt_cell.alignment = align_right
    total_amt_cell.number_format = '₹ #,##0.00'

    for c_idx in range(1, max_col + 1):
        ws.cell(row=curr_row, column=c_idx).border = thick_bottom
        ws.cell(row=curr_row, column=c_idx).fill = fill_section

    curr_row += 2

    # Important Notes
    ws.cell(row=curr_row, column=1, value="Important Notes:").font = font_notes_bold
    curr_row += 1

    notes = [
        "• Consolidated report generated from Quanticus AP Automation Accounts Audit Workstation.",
        "• Payments will only be made to the respective employee's registered bank account; third-party payments are not allowed.",
        "• All attached invoices and digital proofs are audited and archived in the system.",
        "• Crosscheck the account number and IFSC code before disbursal release."
    ]

    for note in notes:
        ws.cell(row=curr_row, column=1, value=note).font = font_notes
        curr_row += 1

    ws.column_dimensions['A'].width = 8   # S.No
    ws.column_dimensions['B'].width = 22  # Voucher #
    ws.column_dimensions['C'].width = 22  # Category
    ws.column_dimensions['D'].width = 14  # Date
    ws.column_dimensions['E'].width = 40  # Description
    ws.column_dimensions['F'].width = 18  # Amount
    ws.column_dimensions['G'].width = 28  # Remarks
    ws.column_dimensions['H'].width = 34  # Company Name

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    clean_emp = "".join(c for c in (single_emp_name or "Employee") if c.isalnum() or c in (" ", "-", "_")).strip()
    filename = f"Consolidated_Reimbursement_Voucher_{clean_emp}.xlsx"
    return filename, output.getvalue()


@frappe.whitelist()
def download_reimbursement_excel(voucher_name: str):
    """
    Dynamically generates the official Employee Expense Reimbursement Voucher
    in Microsoft Excel (.xlsx) format with HRMS legal entity company name.
    """
    filename, filebytes = generate_reimbursement_excel_bytes(voucher_name)
    frappe.response['filename'] = filename
    frappe.response['filecontent'] = filebytes
    frappe.response['type'] = 'binary'


@frappe.whitelist()
def download_consolidated_employee_excel(claim_names: Any = None, employee_name: Optional[str] = None):
    """
    Direct endpoint: Generates ONE single consolidated Excel (.xlsx) containing ALL line items
    across all vouchers for a given employee.
    """
    if isinstance(claim_names, str):
        try:
            claim_names = json.loads(claim_names)
        except Exception:
            claim_names = [claim_names]

    if not claim_names:
        frappe.throw("No voucher names specified for consolidated Excel download.")

    filename, filebytes = generate_consolidated_employee_excel_bytes(claim_names, employee_name=employee_name)
    frappe.response['filename'] = filename
    frappe.response['filecontent'] = filebytes
    frappe.response['type'] = 'binary'


@frappe.whitelist()
def download_batch_consolidated_excel(batch_name: str):
    """
    Direct endpoint: Generates ONE single consolidated Excel (.xlsx) containing ALL claims and line items
    for ALL employees in the entire weekly accounts audit batch, with individual Employee & Bank details
    on every row plus a dedicated Bank Payout Summary tab.
    """
    if not batch_name:
        frappe.throw("Batch name is required.")

    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)
    vouchers = [item.voucher_no for item in (batch.items or []) if item.voucher_no]

    if not vouchers:
        frappe.throw("No vouchers found in this batch to export.")

    filename, filebytes = generate_consolidated_employee_excel_bytes(vouchers, employee_name=f"Full_Batch_{batch_name}", is_batch=True, batch_name=batch_name)
    frappe.response['filename'] = filename
    frappe.response['filecontent'] = filebytes
    frappe.response['type'] = 'binary'


@frappe.whitelist()
def download_multiple_claims_excel_zip(claim_names: Any = None, employee_name: Optional[str] = None):
    """
    Generates Excel vouchers for multiple claims and packages them into a ZIP download.
    If single claim is passed, returns that single .xlsx directly.
    """
    if isinstance(claim_names, str):
        try:
            claim_names = json.loads(claim_names)
        except Exception:
            claim_names = [claim_names]

    if not claim_names:
        frappe.throw("No voucher names specified for Excel download.")

    if len(claim_names) == 1:
        return download_reimbursement_excel(claim_names[0])

    zip_buffer = io.BytesIO()
    file_count = 0
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        clean_claims = _parse_claim_names_list(claim_names)
        for v_name in clean_claims:
            if not v_name:
                continue
            try:
                fn, b_content = generate_reimbursement_excel_bytes(str(v_name))
                zip_file.writestr(fn, b_content)
                file_count += 1
            except Exception as e:
                frappe.log_error(f"Error generating Excel for voucher {v_name}: {e}")

    if file_count == 0:
        frappe.throw("Could not generate Excel vouchers for the selected claims.")

    zip_buffer.seek(0)
    clean_emp = "".join(c for c in (employee_name or "Employee") if c.isalnum() or c in (" ", "-", "_")).strip() or "Employee"
    frappe.response["filename"] = f"{clean_emp[:28]}_Vouchers.zip"
    frappe.response["filecontent"] = zip_buffer.getvalue()
    frappe.response["type"] = "download"


@frappe.whitelist()
def download_batch_jv_audit_excel(batch_name: str):
    """
    Direct endpoint: Generates the exact JV Audit Excel spreadsheet matching the accounting audit format:
    Columns:
    Sr.No | Employee No | Name | Net Pay | Name As Per Bank Records | Bank Ac No | IFSC Code | Company | Remarks | JV | DATE
    """
    if not batch_name:
        frappe.throw("Batch name is required.")

    batch = frappe.get_doc("Weekly Accounts Audit Batch", batch_name)
    items = [it for it in (batch.items or []) if it.voucher_no and it.status not in ("Disputed / Returned", "Returned to Employee", "Returned to Receptionist")]

    if not items:
        frappe.throw("No active vouchers found in this batch to generate JV Excel.")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "JV Audit Sheet"
    ws.views.sheetView[0].showGridLines = True

    # Styling matching the user sample (Sage Green headers, 10pt bold Calibri, thin borders)
    fill_sage_header = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")
    font_header = Font(name="Calibri", size=10, bold=True, color="000000")
    font_bold = Font(name="Calibri", size=10, bold=True, color="000000")
    font_regular = Font(name="Calibri", size=10, bold=False, color="000000")

    border_thin = Border(
        left=Side(style="thin", color="000000"),
        right=Side(style="thin", color="000000"),
        top=Side(style="thin", color="000000"),
        bottom=Side(style="thin", color="000000")
    )

    align_center = Alignment(horizontal="center", vertical="center")
    align_left = Alignment(horizontal="left", vertical="center")
    align_right = Alignment(horizontal="right", vertical="center")

    headers = [
        "Sr.No", "Employee No", "Name", "Travel Expenses", "Food Expenses", "Hotel / Other", "Net Pay",
        "Name As Per Bank Records", "Bank Ac No", "IFSC Code", "Company", "Remarks", "JV", "DATE"
    ]

    col_widths = {
        "A": 7.0,   # Sr.No
        "B": 15.0,  # Employee No
        "C": 26.0,  # Name
        "D": 16.0,  # Travel Expenses
        "E": 15.0,  # Food Expenses
        "F": 15.0,  # Hotel / Other
        "G": 15.0,  # Net Pay
        "H": 26.0,  # Name As Per Bank Records
        "I": 22.0,  # Bank Ac No
        "J": 16.0,  # IFSC Code
        "K": 12.0,  # Company
        "L": 44.0,  # Remarks
        "M": 10.0,  # JV
        "N": 14.0   # DATE
    }
    for col, width in col_widths.items():
        ws.column_dimensions[col].width = width

    ws.row_dimensions[1].height = 28.0

    for col_idx, h_text in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col_idx, value=h_text)
        cell.font = font_header
        cell.fill = fill_sage_header
        cell.border = border_thin
        cell.alignment = align_center

    row_num = 2
    for idx, it in enumerate(items, 1):
        ws.row_dimensions[row_num].height = 20.0

        claim_doc = None
        try:
            claim_doc = frappe.get_doc("Employee Reimbursement Claim", it.voucher_no)
        except Exception:
            pass

        # 1. Sr.No
        c1 = ws.cell(row=row_num, column=1, value=idx)
        c1.alignment = align_center
        c1.font = font_bold
        c1.border = border_thin

        # 2. Employee No
        emp_id = it.employee_id or (claim_doc.employee if claim_doc else "") or ""
        c2 = ws.cell(row=row_num, column=2, value=str(emp_id).strip())
        c2.alignment = align_center
        c2.font = font_regular
        c2.border = border_thin

        # 3. Name
        emp_name = (it.employee_name or (claim_doc.employee_name if claim_doc else "") or "").upper()
        c3 = ws.cell(row=row_num, column=3, value=emp_name)
        c3.alignment = align_left
        c3.font = font_regular
        c3.border = border_thin

        # Split Travel / Food / Hotel+Other for each employee row
        from ap_automation.services.weekly_accounts_batch_service import _compute_voucher_expense_split
        split = _compute_voucher_expense_split(claim_doc) if claim_doc else {"travel_total": 0.0, "food_total": 0.0, "hotel_total": 0.0, "other_total": 0.0}
        travel_amt = flt(split.get("travel_total"))
        food_amt = flt(split.get("food_total"))
        hotel_other_amt = round(flt(split.get("hotel_total")) + flt(split.get("other_total")), 2)

        c_trv = ws.cell(row=row_num, column=4, value=travel_amt)
        c_trv.alignment = align_right
        c_trv.font = font_regular
        c_trv.number_format = "#,##0.00"
        c_trv.border = border_thin

        c_food = ws.cell(row=row_num, column=5, value=food_amt)
        c_food.alignment = align_right
        c_food.font = font_regular
        c_food.number_format = "#,##0.00"
        c_food.border = border_thin

        c_oth = ws.cell(row=row_num, column=6, value=hotel_other_amt)
        c_oth.alignment = align_right
        c_oth.font = font_regular
        c_oth.number_format = "#,##0.00"
        c_oth.border = border_thin

        # 7. Net Pay
        amount = flt(it.sanctioned_amount or it.claimed_amount or (claim_doc.net_payable_amount if claim_doc else 0.0))
        c4 = ws.cell(row=row_num, column=7, value=amount)
        c4.alignment = align_right
        c4.font = font_bold
        c4.number_format = "#,##0.00"
        c4.border = border_thin

        # 8. Name As Per Bank Records
        bank_holder_name = (claim_doc.get("bank_account_name") if claim_doc else "") or emp_name
        c5 = ws.cell(row=row_num, column=8, value=bank_holder_name)
        c5.alignment = align_left
        c5.font = font_regular
        c5.border = border_thin

        # 9. Bank Ac No (Explicitly formatted as text string)
        ac_no = str(it.bank_account_number or (claim_doc.bank_account_number if claim_doc else "") or "").strip()
        c6 = ws.cell(row=row_num, column=9, value=ac_no)
        c6.alignment = align_left
        c6.number_format = "@"
        c6.font = font_regular
        c6.border = border_thin

        # 10. IFSC Code
        ifsc = str(it.bank_ifsc or (claim_doc.bank_ifsc_code if claim_doc else "") or "").strip().upper()
        c7 = ws.cell(row=row_num, column=10, value=ifsc)
        c7.alignment = align_center
        c7.font = font_regular
        c7.border = border_thin

        # 11. Company
        comp = (claim_doc.company if claim_doc else "") or "ACM"
        # If long company name, derive short abbreviation
        if "quanti" in comp.lower():
            comp_abbr = "ACM"
        elif len(comp) > 6:
            comp_abbr = "".join([w[0].upper() for w in comp.split() if w])[:4]
        else:
            comp_abbr = comp.upper()
        c8 = ws.cell(row=row_num, column=11, value=comp_abbr)
        c8.alignment = align_center
        c8.font = font_regular
        c8.border = border_thin

        # 9. Remarks
        cat = it.claim_category or (claim_doc.claim_category if claim_doc else "REIMBURSEMENT")
        remarks_text = f"{cat.upper()} REIMBURSEMENT"
        if "REIMBURSEMENT REIMBURSEMENT" in remarks_text:
            remarks_text = remarks_text.replace("REIMBURSEMENT REIMBURSEMENT", "REIMBURSEMENT")
        c9 = ws.cell(row=row_num, column=12, value=remarks_text)
        c9.alignment = align_left
        c9.font = font_regular
        c9.border = border_thin

        # 10. JV Number
        jv_val = it.jv_number or (claim_doc.jv_number if claim_doc else "") or ""
        # If numeric, store as integer or clean string
        if str(jv_val).strip().isdigit():
            jv_val = int(str(jv_val).strip())
        c10 = ws.cell(row=row_num, column=13, value=jv_val)
        c10.alignment = align_center
        c10.font = font_bold
        c10.border = border_thin

        # 11. DATE
        raw_date = it.jv_date or (claim_doc.jv_date if claim_doc else None) or batch.batch_date or nowdate()
        date_str = getdate(raw_date).strftime("%d-%m-%Y")
        c11 = ws.cell(row=row_num, column=14, value=date_str)
        c11.alignment = align_center
        c11.font = font_regular
        c11.border = border_thin

        row_num += 1

    buffer = io.BytesIO()
    wb.save(buffer)
    buffer.seek(0)
    file_bytes = buffer.getvalue()

    filename = f"Reimbursement_JV_Audit_{batch_name}_{frappe.utils.now_datetime().strftime('%Y%m%d_%H%M%S')}.xlsx"
    frappe.response['filename'] = filename
    frappe.response['filecontent'] = file_bytes
    frappe.response['type'] = 'binary'
