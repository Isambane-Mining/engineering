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

	// One tappable card per fault: name and severity, then details and ticket status. Stacks on a phone.
	function faults_list(faults, selected) {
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
			const picked = index === selected ? "list-group-item-secondary" : "";
			return `<button type="button" class="list-group-item list-group-item-action ${picked}" data-fault="${index}">
				<div class="d-flex justify-content-between align-items-start">
					<b class="mr-2">${esc(fault.indicator)}</b>
					${pill(__(fault.severity), PILLS[fault.severity] || "gray")}
				</div>
				<div class="d-flex justify-content-between align-items-center flex-wrap mt-2">
					<span class="text-muted small mr-2">${esc(fault.detail)}</span>
					${ticket}
				</div>
			</button>`;
		});
		return `<div class="list-group">${items.join("")}</div>`;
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

	function open_tickets(report) {
		const faults = ticket_faults(report.data);
		const machine = [value(report, "asset"), value(report, "asset_category"), value(report, "site")]
			.filter(Boolean)
			.map(esc)
			.join(" · ");
		const dialog = new frappe.ui.Dialog({
			title: __("Fault Tickets"),
			size: "large",
			fields: [
				{ fieldtype: "HTML", fieldname: "machine", options: `<p class="text-muted">${machine}</p>` },
				{ fieldtype: "HTML", fieldname: "faults" },
				{ fieldtype: "Section Break", fieldname: "ticket_section", label: __("Fault Code Ticket"), hidden: 1 },
				{ fieldtype: "Data", fieldname: "fault", label: __("Fault"), read_only: 1 },
				{ fieldtype: "HTML", fieldname: "priority" },
				{ fieldtype: "Column Break" },
				{
					fieldtype: "Select",
					fieldname: "assigned_to",
					label: __("Assigned to"),
					options: TICKET_ROLES.join("\n"),
					default: TICKET_ROLES[0],
				},
				{ fieldtype: "Section Break", fieldname: "action_section", hidden: 1 },
				{ fieldtype: "Small Text", fieldname: "action_taken", label: __("Action taken") },
			],
		});

		const show = (selected) => {
			dialog.fields_dict.faults.$wrapper.html(faults_list(faults, selected));
			const fault = faults[selected];
			dialog.set_df_property("ticket_section", "hidden", !fault);
			dialog.set_df_property("action_section", "hidden", !fault || !fault.ticket);
			if (fault) {
				show_ticket(fault);
			}
			// Last: setting an action shows its button again.
			dialog.get_primary_btn().toggleClass("hide", !fault);
			dialog.get_secondary_btn().toggleClass("hide", !fault || !fault.ticket);
		};

		const show_ticket = (fault) => {
			const closed = fault.ticket_status === "Closed";
			dialog.set_value("fault", fault.indicator);
			dialog.fields_dict.priority.$wrapper.html(
				`<div class="form-group"><label class="control-label">${esc(__("Priority"))}</label>
				<div>${pill(__(fault.severity), PILLS[fault.severity] || "gray")}</div></div>`
			);
			dialog.set_value("assigned_to", fault.ticket ? fault.ticket_assigned_to || "" : TICKET_ROLES[0]);
			dialog.set_df_property("assigned_to", "read_only", fault.ticket ? 1 : 0);
			dialog.set_value("action_taken", fault.ticket_action || "");
			dialog.set_df_property("action_taken", "read_only", closed ? 1 : 0);
			dialog.set_secondary_action_label(__("Print"));
			dialog.set_secondary_action(() => print_ticket(fault.ticket));
			if (!fault.ticket) {
				dialog.set_primary_action(__("Create Ticket"), ({ assigned_to }) => {
					dialog.hide();
					create_ticket(report, fault, assigned_to || TICKET_ROLES[0]);
				});
			} else if (!closed) {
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
		};

		dialog.fields_dict.faults.$wrapper.on("click", "[data-fault]", (event) => {
			show(Number(event.currentTarget.dataset.fault));
		});
		// Start on the worst fault, as the report lists it first.
		show(faults.length ? 0 : -1);
		dialog.show();
	}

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
			// The main button, so it shows in the header on a phone too.
			report.page.set_primary_action(__("Fault Tickets"), () => open_tickets(report));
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
			const colour = PILLS[data.severity] || "gray";
			const label = frappe.utils.escape_html(String(data.severity));
			return `<span class="indicator-pill ${colour}">${label}</span>`;
		},
	};
})();
