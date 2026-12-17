// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

(() => {
	const METHOD = "engineering.engineering.report.top_risk_machines.top_risk_machines";
	// Locations that aren't sites.
	const HIDDEN_LOCATIONS = ["Duplicate Assets", "Sold Assets"];
	const PILLS = {
		Critical: "red",
		High: "red",
		Medium: "orange",
		Watch: "orange",
		Low: "yellow",
		"Data issue": "yellow",
		OK: "green",
		Settled: "gray",
	};

	// Only links into the desk that the server built.
	const desk_link = (url) => typeof url === "string" && url.startsWith("/app/");
	const esc = (value) => frappe.utils.escape_html(String(value == null ? "" : value));

	function settle(report, asset) {
		frappe.prompt(
			[{ fieldname: "note", fieldtype: "Small Text", label: __("What was done"), reqd: 1 }],
			async (values) => {
				await frappe.call({ method: `${METHOD}.settle_machine`, args: { asset, note: values.note }, freeze: true });
				frappe.show_alert({ message: __("{0} settled", [esc(asset)]), indicator: "green" });
				report.refresh();
			},
			__("Settle {0}", [esc(asset)]),
			__("Settle")
		);
	}

	function put_back(report, settlement, asset) {
		frappe.confirm(__("Put {0} back on the list?", [esc(asset)]), async () => {
			await frappe.call({ method: `${METHOD}.put_back_machine`, args: { settlement }, freeze: true });
			frappe.show_alert({ message: __("{0} put back on the list", [esc(asset)]), indicator: "green" });
			report.refresh();
		});
	}

	// All filters on one row on wide screens, two per row on narrow ones (Bootstrap grid classes
	// in place of Frappe's col-md-2).
	const lay_out_filters = (report) => {
		for (const filter of report.filters || []) {
			filter.$wrapper.removeClass("col-md-2").addClass("col-6 col-lg");
		}
	};

	frappe.query_reports["Top Risk Machines"] = {
		filters: [
			{
				fieldname: "site",
				label: __("Site"),
				fieldtype: "Link",
				options: "Location",
				reqd: 1,
				get_query: () => ({ filters: { name: ["not in", HIDDEN_LOCATIONS] } }),
			},
			{
				fieldname: "from_date",
				label: __("From Date"),
				fieldtype: "Date",
				default: frappe.datetime.add_days(frappe.datetime.get_today(), -30),
			},
			{
				fieldname: "to_date",
				label: __("To Date"),
				fieldtype: "Date",
				default: frappe.datetime.get_today(),
			},
			{
				fieldname: "iot_faults",
				label: __("IoT Faults"),
				fieldtype: "Select",
				options: "All\nMedium and up\nHigh and up\nCritical",
				default: "Medium and up",
			},
			{
				fieldname: "risk_level",
				label: __("Risk Level"),
				fieldtype: "Select",
				options: "High and up\nAll",
				default: "High and up",
			},
			{
				fieldname: "show_top",
				label: __("Show Top"),
				fieldtype: "Select",
				options: "All\n10\n20\n50",
				default: "All",
			},
			{
				fieldname: "show_settled",
				label: __("Show Settled"),
				fieldtype: "Check",
				default: 0,
			},
		],

		onload(report) {
			lay_out_filters(report);
			$(report.page.wrapper)
				.off("click.top_risk")
				.on("click.top_risk", "[data-settle]", (event) => {
					event.preventDefault();
					settle(report, $(event.currentTarget).attr("data-settle"));
				})
				.on("click.top_risk", "[data-put-back]", (event) => {
					event.preventDefault();
					const button = $(event.currentTarget);
					put_back(report, button.attr("data-put-back"), button.attr("data-asset"));
				});
		},

		formatter(value, row, column, data, default_formatter) {
			const formatted = default_formatter(value, row, column, data);
			if (!data) {
				return formatted;
			}
			// Settled rows have no figures: leave the cells empty, not 0.
			if (data.settlement && ["breakdowns", "breakdown_hours"].includes(column.fieldname)) {
				return "";
			}
			// A button, like the Machine Report's "Read from" links, opening its Machine Report.
			if (column.fieldname === "asset" && desk_link(data.report_url)) {
				const title = data.machine_name && data.machine_name !== data.asset ? `${data.machine_name} · ` : "";
				return `<a class="btn btn-xs btn-default" href="${esc(data.report_url)}" target="_blank" rel="noopener" title="${esc(title)}${__("Open Machine Report")}">${esc(data.asset)} ↗</a>`;
			}
			if (column.fieldname === "risk" && data.risk) {
				return `<span class="indicator-pill ${PILLS[data.risk] || "gray"}">${esc(data.risk)}</span>`;
			}
			// Level of the highest IoT fault.
			if (column.fieldname === "iot" && data.iot_level) {
				return `<span class="indicator-pill ${PILLS[data.iot_level] || "gray"}">${esc(data.iot_level)}</span>`;
			}
			// Only the button shows; when and by whom it was settled is in its tooltip.
			if (column.fieldname === "status") {
				const title = data.status ? ` title="${esc(data.status)}"` : "";
				if (data.settlement && frappe.model.can_write("Machine Risk Settlement")) {
					return `<button type="button" class="btn btn-xs btn-default" data-put-back="${esc(data.settlement)}" data-asset="${esc(data.asset)}"${title}>${__("Put back")}</button>`;
				}
				if (!data.settlement && frappe.model.can_create("Machine Risk Settlement")) {
					return `<button type="button" class="btn btn-xs btn-default" data-settle="${esc(data.asset)}"${title}>${__("Settle")}</button>`;
				}
				return formatted;
			}
			return formatted;
		},
	};
})();
