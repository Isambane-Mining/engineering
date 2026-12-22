// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

const ENTER_MANUALLY = "Enter manually";
const OPTIONS = "engineering.engineering.doctype.risk_alert_recipients.risk_alert_recipients";

frappe.ui.form.on("Risk Alert Recipients", {
	setup(frm) {
		frm.set_query("role", "recipients", () => ({ query: `${OPTIONS}.get_role_options` }));
		frm.set_query("full_name", "recipients", (doc, cdt, cdn) => ({
			query: `${OPTIONS}.get_name_options`,
			params: { role: locals[cdt][cdn].role || "" },
		}));
		frm.set_query("email", "recipients", (doc, cdt, cdn) => ({
			query: `${OPTIONS}.get_email_options`,
			params: { full_name: locals[cdt][cdn].full_name || "" },
		}));
	},

	refresh(frm) {
		// Typed values that aren't in the dropdown are kept, not cleared.
		for (const fieldname of ["role", "full_name", "email"]) {
			frm.fields_dict.recipients.grid.update_docfield_property(fieldname, "ignore_validation", 1);
		}
	},
});

frappe.ui.form.on("Risk Alert Recipient", {
	role(frm, cdt, cdn) {
		clear_enter_manually(cdt, cdn, "role");
	},

	full_name(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (clear_enter_manually(cdt, cdn, "full_name") || !row.full_name) {
			return;
		}
		frappe.xcall(`${OPTIONS}.get_email_options`, { full_name: row.full_name }).then((options) => {
			const emails = options.filter((option) => option !== ENTER_MANUALLY);
			if (emails.length === 1 && !row.email) {
				frappe.model.set_value(cdt, cdn, "email", emails[0]);
			}
		});
	},

	email(frm, cdt, cdn) {
		clear_enter_manually(cdt, cdn, "email");
	},
});

function clear_enter_manually(cdt, cdn, fieldname) {
	if (locals[cdt][cdn][fieldname] !== ENTER_MANUALLY) {
		return false;
	}
	frappe.model.set_value(cdt, cdn, fieldname, "");
	return true;
}
