# Copyright (c) 2026, Isambane Mining and contributors
# For license information, please see license.txt
"""Site access for the Engineering reports: users limited to certain sites (User Permission on
Location) only get those sites. Users without site restrictions, System Managers and
Administrator get every site."""

import frappe
from frappe import _


def site_allowed(site, allowed_sites, unrestricted=False):
	"""No Location restrictions means every site; otherwise only the listed ones."""
	return unrestricted or not allowed_sites or site in allowed_sites


def check_site_access(site):
	user = frappe.session.user
	unrestricted = user == "Administrator" or "System Manager" in frappe.get_roles(user)
	allowed = frappe.get_all(
		"User Permission", filters={"user": user, "allow": "Location"}, pluck="for_value"
	)
	if not site_allowed(site, allowed, unrestricted):
		frappe.throw(
			_("You don't have access to site {0}.").format(site or _("(none)")), frappe.PermissionError
		)
