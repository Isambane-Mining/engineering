// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

(() => {
	// Machine categories offered in the Category and Asset dropdowns.
	const PLANT_CATEGORIES = [
		"ADT",
		"Compressors",
		"Diesel Bowsers",
		"Dozer",
		"Drills",
		"Excavator",
		"FEL",
		"Generator",
		"GHT",
		"Grader",
		"LDV",
		"Lightning Plant",
		"Loader",
		"Mobile Crusher",
		"RDT",
		"Service Truck",
		"TLB",
		"Vehicles",
		"Water Bowser",
		"Water pump",
	];
	// Locations that aren't sites.
	const HIDDEN_LOCATIONS = ["Duplicate Assets", "Sold Assets"];
	// Filters that only narrow the Asset dropdown; they never run the report.
	const NARROWING = { site: "location", asset_category: "asset_category", item_code: "item_code" };
	const PILLS = {
		Critical: "red",
		High: "red",
		Medium: "orange",
		Watch: "orange",
		Low: "yellow",
		"Data issue": "yellow",
		OK: "green",
	};

	// The fault cards and ticket form, shared with Site Condition Monitoring.
	const FAULT_TICKETS_JS = "/assets/engineering/js/fault_tickets.js";
	// The Site Dashboard's site and a site's top risk machine come from Site Condition Monitoring.
	const TOP_RISK = "engineering.engineering.report.site_condition_monitoring.site_condition_monitoring";

	const value = (report, fieldname) => report.get_filter_value(fieldname) || "";

	// Only links into the desk that the server built.
	const source_link = (url) => typeof url === "string" && url.startsWith("/app/");

	async function asset_details(asset) {
		const response = await frappe.db.get_value("Asset", asset, Object.values(NARROWING));
		return (response && response.message) || {};
	}

	// Clear the asset when it no longer matches Site, Category or Item Code. Returns whether it
	// did: the filter itself only empties a moment later.
	async function clear_mismatched_asset(report) {
		const asset = value(report, "asset");
		if (!asset) {
			return false;
		}
		const details = await asset_details(asset);
		const mismatch = Object.entries(NARROWING).some(
			([fieldname, assetfield]) =>
				value(report, fieldname) && details[assetfield] !== value(report, fieldname)
		);
		if (mismatch) {
			report.set_filter_value("asset", "");
		}
		return mismatch;
	}

	// Clear an asset of another site, then open the site's top risk machine within Category and
	// Item Code.
	async function on_site_change(report) {
		const cleared = await clear_mismatched_asset(report);
		const site = value(report, "site");
		if (!site || (value(report, "asset") && !cleared)) {
			return;
		}
		const asset = await frappe.xcall(`${TOP_RISK}.get_top_machine`, {
			site,
			from_date: value(report, "from_date"),
			to_date: value(report, "to_date"),
			asset_category: value(report, "asset_category"),
			item_code: value(report, "item_code"),
		});
		if (asset && value(report, "site") === site && !value(report, "asset")) {
			report.set_filter_value("asset", asset);
		}
	}

	// Fill empty Site, Category and Item Code from the chosen asset, then run once.
	async function on_asset_change(report) {
		const asset = value(report, "asset");
		if (asset) {
			const details = await asset_details(asset);
			const fill = {};
			for (const [fieldname, assetfield] of Object.entries(NARROWING)) {
				const found = details[assetfield];
				if (found && !value(report, fieldname) && !HIDDEN_LOCATIONS.includes(found)) {
					fill[fieldname] = found;
				}
			}
			if (Object.keys(fill).length) {
				report.set_filter_value(fill);
			}
		}
		report.refresh();
	}

	function asset_filters(report) {
		const filters = { docstatus: 1 };
		filters.asset_category = value(report, "asset_category") || ["in", PLANT_CATEGORIES];
		if (value(report, "site")) {
			filters.location = value(report, "site");
		}
		if (value(report, "item_code")) {
			filters.item_code = value(report, "item_code");
		}
		return filters;
	}

	// The report's fault codes, oil results and deviations that get a card (High and Critical, not
	// dismissed), Critical first, with the machine they belong to.
	function ticket_faults(report) {
		const machine = {
			asset: value(report, "asset"),
			asset_category: value(report, "asset_category"),
			site: value(report, "site"),
		};
		return engineering.fault_tickets
			.card_faults((report.data || []).filter((row) => row.fault_code))
			.map((row) => ({ ...row, ...machine }))
			.sort((a, b) => (b.severity === "Critical") - (a.severity === "Critical"));
	}

	// The fault cards, always shown on the page between the filters and the summary.
	async function render_fault_panel(report) {
		const panel = report.$report_message;
		if (!panel) {
			return;
		}
		if (!value(report, "asset") || !report.data) {
			panel.empty().hide();
			return;
		}
		await frappe.require(FAULT_TICKETS_JS);
		const tickets = engineering.fault_tickets;
		const machine = [value(report, "asset"), value(report, "asset_category"), value(report, "site")];
		panel
			.html(
				tickets.panel(
					__("Fault Tickets"),
					machine.filter(Boolean).join(" · "),
					ticket_faults(report),
					__("No High or Critical faults to ticket.")
				)
			)
			.show();
	}

	// Opening a machine with unattended faults counts as seeing them. The report runs read-only,
	// so the view is logged by its own call; the server skips it when the user already saw the
	// newest of those faults. Returns whether a view was logged.
	async function log_seen(report) {
		const asset = value(report, "asset");
		if (!asset || !report.data) {
			return false;
		}
		await frappe.require(FAULT_TICKETS_JS);
		const unattended = report.data.filter(engineering.fault_tickets.is_unattended);
		const since = unattended
			.map((row) => row.fault_since)
			.filter(Boolean)
			.sort()
			.pop();
		if (!since) {
			return false;
		}
		const logged = await frappe.xcall(
			"engineering.engineering.report.machine_condition_monitoring.machine_condition_monitoring.log_seen",
			{ asset, since }
		);
		if (logged) {
			const seen = { by: frappe.session.user_fullname, at: frappe.datetime.now_datetime() };
			for (const row of unattended) {
				row.seen_by = [...(row.seen_by || []).filter((view) => view.by !== seen.by), seen];
			}
		}
		return logged;
	}

	// All filters on one row on wide screens, two per row on narrow ones (Bootstrap grid classes
	// in place of Frappe's col-md-2).
	const lay_out_filters = (report) => {
		for (const filter of report.filters || []) {
			filter.$wrapper.removeClass("col-md-2").addClass("col-6 col-lg");
		}
	};

	frappe.query_reports["Machine Condition Monitoring"] = {
		filters: [
			{
				fieldname: "site",
				label: __("Site"),
				fieldtype: "Link",
				options: "Location",
				get_query: () => ({ filters: { name: ["not in", HIDDEN_LOCATIONS] } }),
				on_change: on_site_change,
			},
			{
				fieldname: "asset_category",
				label: __("Category"),
				fieldtype: "Link",
				options: "Asset Category",
				get_query: () => ({ filters: { name: ["in", PLANT_CATEGORIES] } }),
				on_change: clear_mismatched_asset,
			},
			{
				fieldname: "item_code",
				label: __("Item Code"),
				fieldtype: "Link",
				options: "Item",
				get_query: () => ({
					filters: {
						is_fixed_asset: 1,
						asset_category:
							value(frappe.query_report, "asset_category") || ["in", PLANT_CATEGORIES],
					},
				}),
				on_change: clear_mismatched_asset,
			},
			{
				fieldname: "asset",
				label: __("Asset"),
				fieldtype: "Link",
				options: "Asset",
				reqd: 1,
				get_query: () => ({ filters: asset_filters(frappe.query_report) }),
				on_change: on_asset_change,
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
		],

		onload(report) {
			lay_out_filters(report);
			// Start on the Site Dashboard's site (and so its top machine) unless a link picked one.
			if (!value(report, "site") && !value(report, "asset")) {
				frappe.xcall(`${TOP_RISK}.get_default_site`).then((site) => {
					if (site && !value(report, "site") && !value(report, "asset")) {
						report.set_filter_value("site", site);
					}
				});
			}
			report.page.wrapper.on("click", "[data-fault-action]", (event) => {
				const button = event.currentTarget;
				const fault = ticket_faults(report)[Number(button.dataset.fault)];
				if (fault) {
					engineering.fault_tickets.act(button.dataset.faultAction, fault, () => report.refresh());
				}
			});
		},

		async after_refresh(report) {
			await render_fault_panel(report);
			if (await log_seen(report)) {
				await render_fault_panel(report);
			}
		},

		formatter(value, row, column, data, default_formatter) {
			const formatted = default_formatter(value, row, column, data);
			if (column.fieldname === "source" && data && source_link(data.source_url)) {
				const href = frappe.utils.escape_html(data.source_url);
				const text = frappe.utils.escape_html(String(data.source || ""));
				return `<a class="btn btn-xs btn-default" href="${href}" target="_blank" rel="noopener" title="${__("Open the records behind this row")}">${text} ↗</a>`;
			}
			if (column.fieldname !== "severity" || !data || !data.severity) {
				return formatted;
			}
			// A dismissed fault doesn't count toward the risk level; who dismissed it and why is in the tooltip.
			if (data.dismissed) {
				const escape = frappe.utils.escape_html;
				const why = [data.dismissed.by, data.dismissed.note].filter(Boolean).join(": ");
				return `<span class="indicator-pill gray" title="${escape(why)}">${escape(__("Dismissed"))}</span>`;
			}
			const colour = data.old ? "gray" : PILLS[data.severity] || "gray";
			const old = data.old ? ` title="${__("Over 3 months old: doesn't count toward the risk level")}"` : "";
			const label = frappe.utils.escape_html(String(data.severity));
			return `<span class="indicator-pill ${colour}"${old}>${label}</span>`;
		},
	};
})();
