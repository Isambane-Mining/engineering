import frappe
from frappe.model.document import Document


class BellFuelImportAttempt(Document):
    def validate(self):
        frappe.throw('Bell Fuel Import History is read-only and managed by the importer.')
