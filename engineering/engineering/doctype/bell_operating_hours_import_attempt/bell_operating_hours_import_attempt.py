import frappe
from frappe.model.document import Document


class BellOperatingHoursImportAttempt(Document):
    def validate(self):
        # Parent saves write child rows through db_update, not this entry point.
        # Block direct REST/client saves of a historical attempt as well.
        frappe.throw('Bell Import History is read-only and managed by the importer.')
