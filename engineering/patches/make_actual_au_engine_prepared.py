"""Run the Actual Availability & Utilisation Engine as a prepared report.

It takes about 20 s for one site and month, so it runs in the background instead of
holding a web worker. Migrate keeps a site's own prepared_report value, so the
report .json alone does not change existing sites.
"""

import frappe

REPORT = "Actual Availability & Utilisation Engine"


def execute():
	if frappe.db.exists("Report", REPORT):
		frappe.db.set_value("Report", REPORT, "prepared_report", 1)
