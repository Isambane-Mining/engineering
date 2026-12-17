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

	// Fault tickets are Mechanical Service Reports; the server reads them back by this text.
	const TICKET_DOCTYPE = "Mechanical Service Report";
	const TICKET_ROLES = [
		"Engineering Supervisor",
		"Engineering Foreman",
		"Engineering Plant Manager",
		"Engineering Area Manager",
		"Engineering Manager",
	];
	const TICKET_PILLS = { Open: "orange", Closed: "green" };
	const TICKET_SEVERITIES = ["Critical", "High"];

	const value = (report, fieldname) => report.get_filter_value(fieldname) || "";
	const esc = (text) => frappe.utils.escape_html(String(text ?? ""));
	const pill = (label, colour) => `<span class="indicator-pill ${colour}">${esc(label)}</span>`;

	// Only links into the desk that the server built.
	const source_link = (url) => typeof url === "string" && url.startsWith("/app/");

	async function asset_details(asset) {
		const response = await frappe.db.get_value("Asset", asset, Object.values(NARROWING));
		return (response && response.message) || {};
	}

	// Clear the asset when it no longer matches Site, Category or Item Code.
	async function clear_mismatched_asset(report) {
		const asset = value(report, "asset");
		if (!asset) {
			return;
		}
		const details = await asset_details(asset);
		const mismatch = Object.entries(NARROWING).some(
			([fieldname, assetfield]) =>
				value(report, fieldname) && details[assetfield] !== value(report, fieldname)
		);
		if (mismatch) {
			report.set_filter_value("asset", "");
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

	// High and Critical fault codes of the report, worst first (the server already sorts them).
	const ticket_faults = (rows) =>
		(rows || []).filter((row) => row.fault_code && TICKET_SEVERITIES.includes(row.severity));

	function ticket_text(fault, assigned_to) {
		return [
			`[${fault.fault_code}] ${fault.indicator}`,
			`Priority: ${fault.severity}`,
			`Assigned to: ${assigned_to}`,
		].join("\n");
	}

	// One tappable card per fault, in Frappe's themed border and radius: name and severity, then details and ticket status. Stacks on a phone.
	function faults_list(faults) {
		if (!faults.length) {
			return `<p class="text-muted">${esc(__("No High or Critical fault codes in this period."))}</p>`;
		}
		const items = faults.map((fault, index) => {
			const ticket = fault.ticket
				? pill(
						fault.ticket_status === "Closed" ? __("Ticket closed") : __("Ticket open"),
						TICKET_PILLS[fault.ticket_status] || "gray"
					)
				: pill(__("No ticket"), "gray");
			return `<div role="button" tabindex="0" class="border rounded p-3 mb-2" data-fault="${index}">
				<div class="d-flex justify-content-between align-items-start">
					<b class="mr-2">${esc(fault.indicator)}</b>
					${pill(__(fault.severity), PILLS[fault.severity] || "gray")}
				</div>
				<div class="d-flex justify-content-between align-items-center flex-wrap mt-2">
					<span class="text-muted small mr-2">${esc(fault.detail)}</span>
					${ticket}
				</div>
			</div>`;
		});
		return items.join("");
	}

	function print_ticket(name) {
		const query = new URLSearchParams({ doctype: TICKET_DOCTYPE, name, trigger_print: 1 });
		window.open(`/printview?${query}`, "_blank", "noopener");
	}

	// Opens a new, unsaved MSR with the fault filled in; the rest is captured on the MSR form.
	function create_ticket(report, fault, assigned_to) {
		frappe.new_doc(TICKET_DOCTYPE, {
			site: value(report, "site"),
			asset: value(report, "asset"),
			service_date: frappe.datetime.get_today(),
			start_time: frappe.datetime.now_datetime(),
			service_breakdown: "Breakdown",
			outsourced: "No",
			description_of_breakdown: ticket_text(fault, assigned_to),
		});
	}

	async function close_ticket(report, fault, action_taken) {
		await frappe.db.set_value(TICKET_DOCTYPE, fault.ticket, {
			description_of_work_done: action_taken,
			end_time: frappe.datetime.now_datetime(),
		});
		frappe.show_alert({ message: __("Ticket {0} closed", [esc(fault.ticket)]), indicator: "green" });
		report.refresh();
	}

	const machine_line = (report) =>
		[value(report, "asset"), value(report, "asset_category"), value(report, "site")]
			.filter(Boolean)
			.map(esc)
			.join(" · ");

	// The fault cards, always shown on the page between the filters and the summary.
	function render_fault_panel(report) {
		const panel = report.$report_message;
		if (!panel) {
			return;
		}
		if (!value(report, "asset") || !report.data) {
			panel.empty().hide();
			return;
		}
		panel
			.html(
				`<div class="text-body">
					<p class="mb-2"><b>${esc(__("Fault Tickets"))}</b> · ${machine_line(report)}</p>
					${faults_list(ticket_faults(report.data))}
				</div>`
			)
			.show();
	}

	// The small ticket form for one fault.
	function open_ticket(report, fault) {
		const closed = fault.ticket_status === "Closed";
		const dialog = new frappe.ui.Dialog({
			title: __("Fault Code Ticket"),
			fields: [
				{ fieldtype: "HTML", fieldname: "machine", options: `<p class="text-muted">${machine_line(report)}</p>` },
				{ fieldtype: "Data", fieldname: "fault", label: __("Fault"), read_only: 1, default: fault.indicator },
				{
					fieldtype: "HTML",
					fieldname: "priority",
					options: `<div class="form-group"><label class="control-label">${esc(__("Priority"))}</label>
						<div>${pill(__(fault.severity), PILLS[fault.severity] || "gray")}</div></div>`,
				},
				{
					fieldtype: "Select",
					fieldname: "assigned_to",
					label: __("Assigned to"),
					options: TICKET_ROLES.join("\n"),
					default: fault.ticket ? fault.ticket_assigned_to || "" : TICKET_ROLES[0],
					read_only: fault.ticket ? 1 : 0,
				},
				{
					fieldtype: "Small Text",
					fieldname: "action_taken",
					label: __("Action taken"),
					default: fault.ticket_action || "",
					read_only: closed ? 1 : 0,
					hidden: fault.ticket ? 0 : 1,
				},
			],
		});
		if (!fault.ticket) {
			dialog.set_primary_action(__("Create Ticket"), ({ assigned_to }) => {
				dialog.hide();
				create_ticket(report, fault, assigned_to || TICKET_ROLES[0]);
			});
		} else {
			dialog.set_secondary_action_label(__("Print"));
			dialog.set_secondary_action(() => print_ticket(fault.ticket));
			if (!closed) {
				dialog.set_primary_action(__("Close Ticket"), ({ action_taken }) => {
					if (!(action_taken || "").trim()) {
						frappe.msgprint(__("Fill in the action taken before closing the ticket."));
						return;
					}
					dialog.hide();
					close_ticket(report, fault, action_taken.trim());
				});
			} else {
				dialog.set_primary_action(__("Open Ticket"), () => frappe.set_route("Form", TICKET_DOCTYPE, fault.ticket));
			}
		}
		dialog.show();
		return dialog;
	}

	// All filters on one row on wide screens, two per row on narrow ones (Bootstrap grid classes
	// in place of Frappe's col-md-2).
	const lay_out_filters = (report) => {
		for (const filter of report.filters || []) {
			filter.$wrapper.removeClass("col-md-2").addClass("col-6 col-lg");
		}
	};

	frappe.query_reports["Machine Report"] = {
		filters: [
			{
				fieldname: "site",
				label: __("Site"),
				fieldtype: "Link",
				options: "Location",
				get_query: () => ({ filters: { name: ["not in", HIDDEN_LOCATIONS] } }),
				on_change: clear_mismatched_asset,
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
			report.page.wrapper.on("click", "[data-fault]", (event) => {
				const fault = ticket_faults(report.data)[Number(event.currentTarget.dataset.fault)];
				if (fault) {
					open_ticket(report, fault);
				}
			});
		},

		after_refresh: render_fault_panel,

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
			const colour = PILLS[data.severity] || "gray";
			const label = frappe.utils.escape_html(String(data.severity));
			return `<span class="indicator-pill ${colour}">${label}</span>`;
		},
	};
})();
