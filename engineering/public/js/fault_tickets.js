// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

// Fault tickets, shared by Machine Report and Top Risk Machines: the fault cards and the small
// ticket form. A ticket is a Mechanical Service Report; the server finds it again by the first
// line of its breakdown description, "[<fault code>] <fault>".
// A fault has asset, asset_category, site, fault_code, indicator, detail and severity, and when
// it has a ticket also ticket, ticket_status, ticket_assigned_to, ticket_action and who opened and
// closed it (ticket_opened_by/_at, ticket_closed_by/_at). An unattended fault (High or Critical,
// not closed) also has seen_by: [{by, at}], who opened the machine in Machine Report since.
frappe.provide("engineering");

engineering.fault_tickets = (() => {
	const DOCTYPE = "Mechanical Service Report";
	const ROLES = [
		"Engineering Supervisor",
		"Engineering Foreman",
		"Engineering Plant Manager",
		"Engineering Area Manager",
		"Engineering Manager",
	];
	// Only these severities get a card.
	const SEVERITIES = ["Critical", "High"];
	const SEVERITY_PILLS = { Critical: "red", High: "red" };
	const TICKET_PILLS = { Open: "orange", Closed: "green" };

	const esc = (text) => frappe.utils.escape_html(String(text ?? ""));
	const pill = (label, colour) => `<span class="indicator-pill ${colour}">${esc(label)}</span>`;
	const severity_pill = (severity) => pill(__(severity), SEVERITY_PILLS[severity] || "gray");
	const machine_line = (fault) =>
		[fault.asset, fault.asset_category, fault.site].filter(Boolean).map(esc).join(" · ");
	const is_unattended = (fault) => SEVERITIES.includes(fault.severity) && fault.ticket_status !== "Closed";
	const when = (at) => (at ? frappe.datetime.str_to_user(at) : "");

	// "Seen by A, B" on a card; only unattended faults carry seen_by.
	function seen_line(fault) {
		if (!Array.isArray(fault.seen_by)) {
			return "";
		}
		const names = fault.seen_by.map((seen) => esc(seen.by)).join(", ");
		const text = names ? `${esc(__("Seen by"))} ${names}` : esc(__("Not seen yet"));
		return `<div class="text-muted small mt-1">${text}</div>`;
	}

	// Who opened, closed and saw it, for the ticket form.
	function history(fault) {
		const lines = [];
		if (fault.ticket_opened_by) {
			lines.push(`${esc(__("Opened by"))} ${esc(fault.ticket_opened_by)} · ${esc(when(fault.ticket_opened_at))}`);
		}
		if (fault.ticket_status === "Closed") {
			// Tickets closed before closers were recorded have no name.
			const closed = fault.ticket_closed_by
				? `${esc(__("Closed by"))} ${esc(fault.ticket_closed_by)}`
				: esc(__("Closed"));
			lines.push(`${closed} · ${esc(when(fault.ticket_closed_at))}`);
		}
		if (Array.isArray(fault.seen_by)) {
			const seen = fault.seen_by.map((view) => `${esc(view.by)} ${esc(when(view.at))}`).join(", ");
			lines.push(seen ? `${esc(__("Seen by"))} ${seen}` : esc(__("Not seen yet")));
		}
		return lines.map((line) => `<div>${line}</div>`).join("");
	}

	function ticket_text(fault, assigned_to) {
		return [
			`[${fault.fault_code}] ${fault.indicator}`,
			`Priority: ${fault.severity}`,
			`Assigned to: ${assigned_to}`,
		].join("\n");
	}

	function ticket_pill(fault) {
		if (!fault.ticket) {
			return pill(__("No ticket"), "gray");
		}
		const label = fault.ticket_status === "Closed" ? __("Ticket closed") : __("Ticket open");
		return pill(label, TICKET_PILLS[fault.ticket_status] || "gray");
	}

	// One tappable card per fault, in Frappe's themed border and radius: name and severity, then
	// details and ticket status. Two per row on wide screens, one on narrow ones (Bootstrap grid).
	// with_machine puts the asset before the fault.
	function cards(faults, empty_text, { with_machine = false } = {}) {
		if (!faults.length) {
			return `<p class="text-muted">${esc(empty_text)}</p>`;
		}
		const items = faults
			.map((fault, index) => {
				const name = with_machine ? `${esc(fault.asset)} · ${esc(fault.indicator)}` : esc(fault.indicator);
				return `<div class="col-12 col-lg-6 mb-2">
				<div role="button" tabindex="0" class="border rounded p-3 h-100" data-fault="${index}">
					<div class="d-flex justify-content-between align-items-start">
						<b class="mr-2">${name}</b>
						${severity_pill(fault.severity)}
					</div>
					<div class="d-flex justify-content-between align-items-center flex-wrap mt-2">
						<span class="text-muted small mr-2">${esc(fault.detail)}</span>
						${ticket_pill(fault)}
					</div>
					${seen_line(fault)}
				</div>
				</div>`;
			})
			.join("");
		return `<div class="row">${items}</div>`;
	}

	// The cards under a bold title, for a report's message area.
	function panel(title, subtitle, faults, empty_text, options) {
		const after = subtitle ? ` · ${esc(subtitle)}` : "";
		return `<div class="text-body">
			<p class="mb-2"><b>${esc(title)}</b>${after}</p>
			${cards(faults, empty_text, options)}
		</div>`;
	}

	function print_ticket(name) {
		const query = new URLSearchParams({ doctype: DOCTYPE, name, trigger_print: 1 });
		window.open(`/printview?${query}`, "_blank", "noopener");
	}

	// Opens a new, unsaved MSR with the fault filled in; the rest is captured on the MSR form.
	function create_ticket(fault, assigned_to) {
		frappe.new_doc(DOCTYPE, {
			site: fault.site || "",
			asset: fault.asset,
			service_date: frappe.datetime.get_today(),
			start_time: frappe.datetime.now_datetime(),
			service_breakdown: "Breakdown",
			outsourced: "No",
			description_of_breakdown: ticket_text(fault, assigned_to),
		});
	}

	async function close_ticket(fault, action_taken, on_closed) {
		await frappe.db.set_value(DOCTYPE, fault.ticket, {
			description_of_work_done: action_taken,
			end_time: frappe.datetime.now_datetime(),
		});
		frappe.show_alert({ message: __("Ticket {0} closed", [esc(fault.ticket)]), indicator: "green" });
		on_closed && on_closed();
	}

	// The small ticket form for one fault. on_closed runs after a ticket is closed.
	function open(fault, on_closed) {
		const closed = fault.ticket_status === "Closed";
		const dialog = new frappe.ui.Dialog({
			title: __("Fault Code Ticket"),
			fields: [
				{ fieldtype: "HTML", fieldname: "machine", options: `<p class="text-muted">${machine_line(fault)}</p>` },
				{ fieldtype: "HTML", fieldname: "history", options: `<div class="text-muted small mb-3">${history(fault)}</div>` },
				{ fieldtype: "Data", fieldname: "fault", label: __("Fault"), read_only: 1, default: fault.indicator },
				{
					fieldtype: "HTML",
					fieldname: "priority",
					options: `<div class="form-group"><label class="control-label">${esc(__("Priority"))}</label>
						<div>${severity_pill(fault.severity)}</div></div>`,
				},
				{
					fieldtype: "Select",
					fieldname: "assigned_to",
					label: __("Assigned to"),
					options: ROLES.join("\n"),
					default: fault.ticket ? fault.ticket_assigned_to || "" : ROLES[0],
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
				create_ticket(fault, assigned_to || ROLES[0]);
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
					return close_ticket(fault, action_taken.trim(), on_closed);
				});
			} else {
				dialog.set_primary_action(__("Open Ticket"), () => frappe.set_route("Form", DOCTYPE, fault.ticket));
			}
		}
		dialog.show();
		return dialog;
	}

	return { SEVERITIES, cards, panel, open, ticket_text, is_unattended };
})();
