"""Run the Availability & Utilisation Report live again.

It became a prepared report while it ignored its date filters and read the whole table.
It now runs in well under a second. Migrate keeps a site's own prepared_report value, so
the report .json alone does not change existing sites.
"""

import frappe

REPORT = "Availability & Utilisation Report"


def execute():
	if frappe.db.exists("Report", REPORT):
		frappe.db.set_value("Report", REPORT, "prepared_report", 0)
