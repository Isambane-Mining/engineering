// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

// Fault cards, shared by Machine Condition Monitoring and Site Condition Monitoring. Each High or Critical fault code
// gets a card with two actions:
// - Dismiss: settles that fault code (a Machine Risk Settlement with a note); it leaves the cards
//   until it comes in again. Open tickets can be dismissed too.
// - Open ticket: a new Mechanical Service Report with the machine, site and fault filled in; it
//   closes the ticket once it is Closed (has an end time).
// A bad oil result and an open Pre-Use deviation are faults too, with fault_code "OIL <component>"
// or "DEV <deviation>" and a ticket_text for the MSR's description.
// A fault has asset, asset_category, site, fault_code, indicator, detail and severity; with a
// ticket also ticket, ticket_status and ticket_opened_by/_at; when dismissed, dismissed. An
// unattended fault (High or Critical, not dismissed, not closed) also has seen_by: [{by, at}].
frappe.provide("engineering");

engineering.fault_tickets = (() => {
	const DOCTYPE = "Mechanical Service Report";
	const SETTLEMENT = "Machine Risk Settlement";
	const RECIPIENTS = "Risk Alert Recipients";
	const DISMISS_METHOD = "engineering.engineering.report.machine_condition_monitoring.machine_condition_monitoring.dismiss_fault";
	// Only these severities get a card.
	const SEVERITIES = ["Critical", "High"];
	const SEVERITY_PILLS = { Critical: "red", High: "red" };
	const TICKET_PILLS = { Open: "orange", Closed: "green" };
	// The MSR's Breakdown / Maintenance group for a fault, from words in its name; the first match
	// wins, so harsh braking is operator behaviour, not brakes. Anything else is Other.
	const FAULT_GROUPS = [
		["Oil Sample Feedback", /^oil: /i],
		["Pre-Use Inspection", /^deviation: /i],
		["Operator Behaviour", /harsh|over ?speed|abuse/i],
		["Brakes", /brake/i],
		["Cooling System", /coolant|overheat|radiator/i],
		["Engine Oil", /engine oil|oil pressure/i],
		["Transmission", /transmission|gearbox/i],
		["Hydraulics", /hydraulic/i],
		["Electrical", /battery|voltage|alternator|electric/i],
	];
	const is_oil = (fault) => String(fault.fault_code || "").startsWith("OIL ");
	const fault_group = (fault) =>
		(FAULT_GROUPS.find(([, words]) => words.test(fault.indicator || "")) || ["Other"])[0];

	const esc = (text) => frappe.utils.escape_html(String(text ?? ""));
	const pill = (label, colour) => `<span class="indicator-pill ${colour}">${esc(label)}</span>`;
	const severity_pill = (severity) => pill(__(severity), SEVERITY_PILLS[severity] || "gray");
	const is_unattended = (fault) =>
		SEVERITIES.includes(fault.severity) && fault.ticket_status !== "Closed" && !fault.dismissed;
	// The faults that get a card: High and Critical, not dismissed.
	const card_faults = (faults) =>
		faults.filter((fault) => SEVERITIES.includes(fault.severity) && !fault.dismissed);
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

	function ticket_line(fault) {
		if (!fault.ticket) {
			return "";
		}
		const opened = fault.ticket_opened_by
			? ` · ${esc(__("opened by"))} ${esc(fault.ticket_opened_by)} ${esc(when(fault.ticket_opened_at))}`
			: "";
		return `<div class="text-muted small mt-1">${esc(fault.ticket)}${opened}</div>`;
	}

	function ticket_pill(fault) {
		if (!fault.ticket) {
			return pill(__("No ticket"), "gray");
		}
		const label = fault.ticket_status === "Closed" ? __("Ticket closed") : __("Ticket open");
		return pill(label, TICKET_PILLS[fault.ticket_status] || "gray");
	}

	function buttons(fault, index) {
		const button = (action, label, style) =>
			`<button type="button" class="btn btn-xs ${style} mr-2" data-fault-action="${action}" data-fault="${index}">${esc(label)}</button>`;
		const parts = [];
		if (frappe.model.can_create(SETTLEMENT)) {
			parts.push(button("dismiss", __("Dismiss"), "btn-default"));
		}
		if (fault.ticket) {
			parts.push(button("view", __("View ticket"), "btn-default"));
		} else if (frappe.model.can_create(DOCTYPE)) {
			parts.push(button("open", __("Open ticket"), "btn-primary"));
		}
		return parts.length ? `<div class="mt-2">${parts.join("")}</div>` : "";
	}

	// The first card, in Frappe's info colour so it doesn't read as a fault: a link to who gets
	// the fault alerts, for those who may open that page.
	function recipients_card() {
		if (!frappe.model.can_read(RECIPIENTS)) {
			return "";
		}
		return `<div class="col-12 col-lg-6 mb-2">
			<div class="alert alert-info h-100 mb-0">
				<b>${esc(__(RECIPIENTS))}</b>
				<div class="small mt-2">${esc(__("Who gets the shift summary and the Critical fault alerts for each site."))}</div>
				<div class="mt-2"><a class="btn btn-xs btn-default" href="/app/risk-alert-recipients">${esc(__("Edit recipients"))}</a></div>
			</div>
		</div>`;
	}

	// One card per fault, in Frappe's themed border and radius: name and severity, details and
	// ticket status, who saw it, then the actions. Two per row on wide screens, one on narrow
	// ones (Bootstrap grid), after the recipients card. with_machine puts the asset before the fault.
	function cards(faults, empty_text, { with_machine = false } = {}) {
		const fault_cards = faults
			.map((fault, index) => {
				const name = with_machine ? `${esc(fault.asset)} · ${esc(fault.indicator)}` : esc(fault.indicator);
				return `<div class="col-12 col-lg-6 mb-2">
				<div class="border rounded p-3 h-100">
					<div class="d-flex justify-content-between align-items-start">
						<b class="mr-2">${name}</b>
						${severity_pill(fault.severity)}
					</div>
					<div class="d-flex justify-content-between align-items-center flex-wrap mt-2">
						<span class="text-muted small mr-2">${esc(fault.detail)}</span>
						${ticket_pill(fault)}
					</div>
					${ticket_line(fault)}
					${seen_line(fault)}
					${buttons(fault, index)}
				</div>
				</div>`;
			})
			.join("");
		const items = recipients_card() + fault_cards;
		const empty = faults.length ? "" : `<p class="text-muted">${esc(empty_text)}</p>`;
		return `${items ? `<div class="row">${items}</div>` : ""}${empty}`;
	}

	// The cards under a bold title, for a report's message area.
	function panel(title, subtitle, faults, empty_text, options) {
		const after = subtitle ? ` · ${esc(subtitle)}` : "";
		return `<div class="text-body">
			<p class="mb-2"><b>${esc(title)}</b>${after}</p>
			${cards(faults, empty_text, options)}
		</div>`;
	}

	// A new, unsaved MSR with the fault filled in; the rest is captured on the form.
	function open_ticket(fault) {
		// The fault code first: the MSR's site trigger keeps the machine of an MSR with one.
		frappe.new_doc(DOCTYPE, {
			fault_code: fault.fault_code,
			priority: fault.severity,
			site: fault.site || "",
			service_date: frappe.datetime.get_today(),
			asset: fault.asset,
			service_breakdown: is_oil(fault) ? "Inspection" : "Breakdown",
			breakdown_reason: fault_group(fault),
			description_of_breakdown:
				fault.ticket_text ||
				[`[${fault.fault_code}] ${fault.indicator}`, fault.detail].filter(Boolean).join("\n"),
		});
	}

	function dismiss(fault, on_done) {
		frappe.prompt(
			[{ fieldname: "note", fieldtype: "Small Text", label: __("Why is it dismissed?"), reqd: 1 }],
			async ({ note }) => {
				await frappe.xcall(DISMISS_METHOD, { asset: fault.asset, fault_code: fault.fault_code, note });
				frappe.show_alert({ message: __("{0} dismissed", [esc(fault.indicator)]), indicator: "green" });
				on_done && on_done();
			},
			__("Dismiss {0} on {1}", [esc(fault.indicator), esc(fault.asset)]),
			__("Dismiss")
		);
	}

	// Runs a card button's action. on_done runs after a dismissal is saved.
	function act(action, fault, on_done) {
		if (action === "dismiss") {
			dismiss(fault, on_done);
		} else if (action === "open") {
			open_ticket(fault);
		} else if (action === "view" && fault.ticket) {
			frappe.set_route("Form", DOCTYPE, fault.ticket);
		}
	}

	return { SEVERITIES, FAULT_GROUPS, cards, panel, card_faults, act, is_unattended, fault_group };
})();
