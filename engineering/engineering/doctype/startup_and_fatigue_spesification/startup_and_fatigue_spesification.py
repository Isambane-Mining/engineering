# Copyright (c) 2026, BuFf0k and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class StartupandFatiguespesification(Document):
    def validate(self):
        planned = flt(self.planned_work_hours)
        calculation = flt(self.industry_calculation_hours)
        if not 0 <= planned <= 12 or not 0 <= calculation <= 12:
            frappe.throw(_("Planned Work Hours and Industry Calculation Hours must be between 0 and 12."))
        if calculation and planned > calculation:
            frappe.throw(_("Planned Work Hours cannot exceed Industry Calculation Hours."))
