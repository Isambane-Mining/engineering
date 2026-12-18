"""Prepares A&U Engine (24) every night for each site's production month.

It uses the Daily A&U Dashboard's default filters, so the dashboard can read
the prepared result instead of running the engine live. Each Prepared Report
runs on the long queue (Frappe enqueues it on insert).
"""

from datetime import timedelta

import frappe
from frappe.utils import getdate, nowdate

ENGINE_24 = "Availability and Utilisation Engine (24)"
DASHBOARD_OWNERSHIP = "Isambane & Excavo Assets"
# Breakdowns and pre-use are still captured for about a week after a production month ends.
LATE_DAYS = 7


def get_dashboard_periods(plans, today):
	"""Return (site, from_date, to_date) for each site's latest plan, picked as the dashboard does."""
	latest = {}
	for plan in sorted(plans, key=lambda plan: plan.prod_month_end_date):
		latest[plan.location] = plan
	return [
		(site, plan.prod_month_start_date, min(plan.prod_month_end_date, today))
		for site, plan in sorted(latest.items())
		if plan.prod_month_start_date <= today
		and plan.prod_month_end_date >= today - timedelta(days=LATE_DAYS)
	]


def prepare_engine_24_reports():
	from frappe.core.doctype.prepared_report.prepared_report import process_filters_for_prepared_report

	from engineering.engineering.page.daily_availability_and_utilization_dashboard.daily_availability_and_utilization_dashboard import (
		industry_filters,
	)

	plans = frappe.get_all(
		"Monthly Production Planning",
		filters={
			"location": ("is", "set"),
			"prod_month_start_date": ("is", "set"),
			"prod_month_end_date": ("is", "set"),
		},
		fields=["location", "prod_month_start_date", "prod_month_end_date"],
	)
	for site, from_date, to_date in get_dashboard_periods(plans, getdate(nowdate())):
		filters = industry_filters(site, str(from_date), str(to_date), None, DASHBOARD_OWNERSHIP)
		frappe.get_doc(
			{
				"doctype": "Prepared Report",
				"report_name": ENGINE_24,
				"filters": process_filters_for_prepared_report(filters),
			}
		).insert(ignore_permissions=True)
