# Copyright (c) 2026, Quanti and contributors
# For license information, please see license.txt

import frappe
from frappe.model.naming import make_autoname
from frappe.model.document import Document
from frappe.utils import getdate, nowdate

VALID_ACCOUNTING_HEADS = {
	"",
	"STAFF WELFARE",
	"FOOD EXPENSES",
	"HOTEL EXPENSES",
	"OFFICE EXPENSES",
	"OFFICE EXPENSES - GROCERY",
	"OFFICE EXPENSES - POOJA",
	"PRINTING & STATIONARY",
	"COURIER CHARGES",
	"POWER & FUEL EXPENSES",
	"TRAVEL EXPENSES",
	"OTHER EXPENSES",
	"OTHER / VENDOR LEDGER"
}


def format_fiscal_week_label(date_val=None) -> str:
	d = getdate(date_val or nowdate())
	iso_year, iso_week, _ = d.isocalendar()
	return f"Week {iso_week:02d} ({iso_year}-W{iso_week:02d})"


class WeeklyAccountsAuditBatch(Document):
	def autoname(self):
		if getattr(self, "name", None):
			return
		from ap_automation.services.naming_service import make_ap_autoname
		self.name = make_ap_autoname(self, "ReimbBatch", mode="weekly", digits=2)

	def validate(self):
		"""
		Auto-populate Fiscal Week Label with Week Number (e.g. Week 51 (2026-W51))
		and sanitize expense_head while preserving valid single or multi-head labels
		(e.g. 'TRAVEL EXPENSES + HOTEL EXPENSES').
		"""
		if getattr(self, "batch_date", None):
			cur_week = str(getattr(self, "week_number", "") or "").strip()
			if not cur_week or "Week " not in cur_week:
				self.week_number = format_fiscal_week_label(self.batch_date)

		for row in getattr(self, "items", []):
			raw_head = str(getattr(row, "expense_head", "") or "").strip().upper()
			if not raw_head:
				row.expense_head = ""
				continue
			parts = [p.strip() for p in raw_head.split("+") if p.strip()]
			valid_parts = [p for p in parts if p in VALID_ACCOUNTING_HEADS]
			if valid_parts:
				row.expense_head = " + ".join(dict.fromkeys(valid_parts))
			else:
				row.expense_head = ""
