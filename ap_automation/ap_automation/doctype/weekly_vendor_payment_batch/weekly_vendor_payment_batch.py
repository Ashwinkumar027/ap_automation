# Copyright (c) 2026, Quanti and contributors
# For license information, please see license.txt

import frappe
from frappe.model.naming import make_autoname
from frappe.model.document import Document
from frappe.utils import getdate, nowdate

class WeeklyVendorPaymentBatch(Document):
	def autoname(self):
		if getattr(self, "name", None):
			return
		from ap_automation.services.naming_service import make_ap_autoname
		self.name = make_ap_autoname(self, "VendorBatch", mode="weekly", digits=2)

