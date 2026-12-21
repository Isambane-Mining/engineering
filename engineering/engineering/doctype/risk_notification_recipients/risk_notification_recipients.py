# Copyright (c) 2026, Isambane Mining and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class RiskNotificationRecipients(Document):
	def validate(self):
		for row in self.recipients:
			if not (row.email or row.whatsapp_number):
				frappe.throw(_("Row {0}: give an email or a WhatsApp number.").format(row.idx))
