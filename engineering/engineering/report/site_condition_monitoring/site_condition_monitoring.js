// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

(() => {
	const METHOD = "engineering.engineering.report.site_condition_monitoring.site_condition_monitoring";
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

	// The fault cards and ticket form, shared with Machine Condition Monitoring.
	const FAULT_TICKETS_JS = "/assets/engineering/js/fault_tickets.js";
	// Five, so with the recipients card the panel stays three rows of two.
	const TOP_FAULTS = 5;
	const FAULT_RANK = { Critical: 2, High: 1 };

	// The site's worst fault codes and oil results that get a card: Critical before High, then in
	// the machines' ranking order.
	function top_faults(report) {
		const site = report.get_filter_value("site") || "";
		const faults = (report.data || []).flatMap((row, order) =>
			(row.faults || []).map((fault) => ({
				...fault,
				asset: row.asset,
				asset_category: row.category,
				site,
				order,
			}))
		);
		return engineering.fault_tickets
			.card_faults(faults)
			.sort((a, b) => (FAULT_RANK[b.severity] || 0) - (FAULT_RANK[a.severity] || 0) || a.order - b.order)
			.slice(0, TOP_FAULTS);
	}

	// The top fault cards, always shown on the page between the filters and the summary.
	async function render_fault_panel(report) {
		const panel = report.$report_message;
		if (!panel) {
			return;
		}
		if (!report.data) {
			panel.empty().hide();
			return;
		}
		await frappe.require(FAULT_TICKETS_JS);
		panel
			.html(
				engineering.fault_tickets.panel(
					__("Top {0} Fault Tickets", [TOP_FAULTS]),
					report.get_filter_value("site") || "",
					top_faults(report),
					__("No High or Critical faults or oil results to ticket."),
					{ with_machine: true }
				)
			)
			.show();
	}

	// All filters on one row on wide screens, two per row on narrow ones (Bootstrap grid classes
	// in place of Frappe's col-md-2).
	const lay_out_filters = (report) => {
		for (const filter of report.filters || []) {
			filter.$wrapper.removeClass("col-md-2").addClass("col-6 col-lg");
		}
	};

	frappe.query_reports["Site Condition Monitoring"] = {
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
			// Start on the Site Dashboard's site unless a link already picked one; the filter stays editable.
			if (!report.get_filter_value("site")) {
				frappe
					.call({ method: "engineering.engineering.report.site_condition_monitoring.site_condition_monitoring.get_default_site" })
					.then(({ message: site }) => {
						if (site && !report.get_filter_value("site")) {
							report.set_filter_value("site", site);
						}
					});
			}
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
				})
				.on("click.top_risk", "[data-fault-action]", (event) => {
					const button = $(event.currentTarget);
					const fault = top_faults(report)[Number(button.attr("data-fault"))];
					if (fault) {
						engineering.fault_tickets.act(button.attr("data-fault-action"), fault, () => report.refresh());
					}
				});
		},

		after_refresh: render_fault_panel,

		formatter(value, row, column, data, default_formatter) {
			const formatted = default_formatter(value, row, column, data);
			if (!data) {
				return formatted;
			}
			// Settled rows have no figures: leave the cells empty, not 0.
			if (data.risk === "Settled" && ["breakdowns", "breakdown_hours"].includes(column.fieldname)) {
				return "";
			}
			// A button, like Machine Condition Monitoring's "Read from" links, opening the machine there.
			if (column.fieldname === "asset" && desk_link(data.report_url)) {
				const title = data.machine_name && data.machine_name !== data.asset ? `${data.machine_name} · ` : "";
				return `<a class="btn btn-xs btn-default" href="${esc(data.report_url)}" target="_blank" rel="noopener" title="${esc(title)}${__("Open Machine Condition Monitoring")}">${esc(data.asset)} ↗</a>`;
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
				// Settled by its faults being handled: it comes back by itself when one comes in again.
				if (data.risk !== "Settled" && frappe.model.can_create("Machine Risk Settlement")) {
					return `<button type="button" class="btn btn-xs btn-default" data-settle="${esc(data.asset)}"${title}>${__("Settle")}</button>`;
				}
				return formatted;
			}
			return formatted;
		},
	};
})();
