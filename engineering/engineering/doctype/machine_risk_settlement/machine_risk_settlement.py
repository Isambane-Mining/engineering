# Copyright (c) 2026, Isambane Mining and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import now_datetime


class MachineRiskSettlement(Document):
	def validate(self):
		self.note = (self.note or "").strip()
		if not self.note:
			frappe.throw(_("Add a note on what was done."))
		if self.is_new():
			self.settled_on = self.settled_on or now_datetime()
			self.settled_by = self.settled_by or frappe.session.user
		if self.reopened and not self.reopened_on:
			self.reopened_on = now_datetime()
			self.reopened_by = frappe.session.user
