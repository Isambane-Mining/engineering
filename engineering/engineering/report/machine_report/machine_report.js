// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

frappe.query_reports["Machine Report"] = {
	filters: [
		{
			fieldname: "asset",
			label: __("Asset"),
			fieldtype: "Link",
			options: "Asset",
			reqd: 1,
		},
		{
			fieldname: "shift_date",
			label: __("Shift Date"),
			fieldtype: "Date",
			default: frappe.datetime.get_today(),
			reqd: 1,
		},
		{
			fieldname: "shift",
			label: __("Shift"),
			fieldtype: "Select",
			options: "Day\nNight\nMorning\nAfternoon",
			default: "Day",
			reqd: 1,
		},
		{
			fieldname: "window_days",
			label: __("Window (days)"),
			fieldtype: "Int",
			default: 30,
		},
		{
			fieldname: "min_severity",
			label: __("Min. IoT Severity"),
			fieldtype: "Select",
			options: "Low\nMedium\nHigh\nCritical",
			default: "Medium",
		},
	],

	formatter(value, row, column, data, default_formatter) {
		const formatted = default_formatter(value, row, column, data);
		if (column.fieldname !== "severity" || !data || !data.severity) {
			return formatted;
		}
		const colours = {
			Critical: "red",
			High: "red",
			Medium: "orange",
			Watch: "orange",
			Low: "yellow",
			"Data issue": "yellow",
			OK: "green",
		};
		const colour = colours[data.severity] || "gray";
		const label = frappe.utils.escape_html(String(data.severity));
		return `<span class="indicator-pill ${colour}">${label}</span>`;
	},
};
