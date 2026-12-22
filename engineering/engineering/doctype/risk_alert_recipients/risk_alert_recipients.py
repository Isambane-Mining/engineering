# Copyright (c) 2026, Isambane Mining and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.permissions import AUTOMATIC_ROLES
from frappe.utils import validate_email_address, validate_phone_number_with_country_code

# The last option of the Role, Name and Email dropdowns: picking it empties the cell for typing.
ENTER_MANUALLY = "Enter manually"
TYPED_FIELDS = ("role", "full_name", "email")


class RiskAlertRecipients(Document):
	def validate(self):
		for row in self.recipients:
			for fieldname in (*TYPED_FIELDS, "whatsapp_number"):
				value = (row.get(fieldname) or "").strip()
				row.set(fieldname, "" if value == ENTER_MANUALLY else value)
			if not (row.email or row.whatsapp_number):
				frappe.throw(_("Row {0}: give an email or a WhatsApp number.").format(row.idx))
			if row.email and ("," in row.email or validate_email_address(row.email) != row.email):
				frappe.throw(
					_("Row {0}: {1} is not a valid email address.").format(row.idx, frappe.bold(row.email))
				)
			validate_phone_number_with_country_code(
				row.whatsapp_number, label=_("WhatsApp (row {0})").format(row.idx)
			)


@frappe.whitelist()
def get_role_options(txt=""):
	frappe.has_permission("Risk Alert Recipients", "write", throw=True)
	roles = frappe.get_all(
		"Role",
		filters={
			"disabled": 0,
			"desk_access": 1,
			"name": ["not in", AUTOMATIC_ROLES],
			"role_name": ["like", f"%{txt}%"],
		},
		pluck="name",
		order_by="name",
	)
	return [*roles, ENTER_MANUALLY]


@frappe.whitelist()
def get_name_options(role="", txt=""):
	"""Enabled users, only those with the row's role when it is a role on the system."""
	frappe.has_permission("Risk Alert Recipients", "write", throw=True)
	not_people = ("Administrator", "Guest")
	filters = {"enabled": 1, "user_type": "System User", "name": ["not in", not_people]}
	if role and frappe.db.exists("Role", role):
		with_role = frappe.get_all("Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent")
		filters["name"] = ["in", [user for user in with_role if user not in not_people] or [""]]
	users = frappe.get_all(
		"User",
		filters=filters,
		or_filters={"full_name": ["like", f"%{txt}%"], "email": ["like", f"%{txt}%"]},
		fields=["full_name", "email"],
		order_by="full_name",
	)
	# All objects: Frappe's dropdown only turns a list of plain strings into options.
	return [{"value": user.full_name, "description": user.email} for user in users] + [
		{"value": ENTER_MANUALLY}
	]


@frappe.whitelist()
def get_email_options(full_name="", txt=""):
	frappe.has_permission("Risk Alert Recipients", "write", throw=True)
	emails = (
		frappe.get_all(
			"User",
			filters={"enabled": 1, "full_name": full_name, "email": ["like", f"%{txt}%"]},
			pluck="email",
			order_by="email",
		)
		if full_name
		else []
	)
	return [*emails, ENTER_MANUALLY]
