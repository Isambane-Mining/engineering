"""Run both Availability and Utilisation Engines as prepared reports.

Three months over all sites take about 26 s. Pages that need the numbers import the engine
module directly, so they are not affected. Migrate keeps a site's own prepared_report value,
so the report .json alone does not change existing sites.
"""

import frappe

REPORTS = ("Availability and Utilisation Engine", "Availability and Utilisation Engine (24)")


def execute():
	for report in REPORTS:
		if frappe.db.exists("Report", report):
			frappe.db.set_value("Report", report, "prepared_report", 1)
