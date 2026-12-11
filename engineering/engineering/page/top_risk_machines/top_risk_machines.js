// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

// Top Risk Machines: a site's machines ranked by their Machine Report findings.
// Styling comes from existing Engineering classes (re-*, pm-*) and Frappe's buttons.
(() => {
	const METHOD = "engineering.engineering.page.top_risk_machines.top_risk_machines";
	const REPORT = "Machine Report";
	const HIDDEN_LOCATIONS = ["Duplicate Assets", "Sold Assets"];

	const esc = (value) => frappe.utils.escape_html(value == null ? "" : String(value));
	const plural = (count, one, many) => `${count} ${count === 1 ? __(one) : __(many)}`;

	class TopRiskMachines {
		constructor(wrapper) {
			this.page = frappe.ui.make_app_page({
				parent: wrapper,
				title: __("Top Risk Machines"),
				single_column: true,
			});
			$(wrapper).addClass("reliability-engineering-page");
			this.token = 0;
			this.data = null;
			this.build();
			this.ready = this.initialize();
		}

		build() {
			this.root = $(`<div class="re-shell">
				<header class="re-header"><div>
					<div class="re-eyebrow">${__("ENGINEERING / RISK")}</div>
					<h2>${__("Top Risk Machines")}</h2>
					<p>${__("Machines ranked by their Machine Report findings: high-severity IoT faults first, then paper checks, then other IoT faults. Select a machine to open its Machine Report. Settle a machine once it has been dealt with.")}</p>
				</div><span class="re-period"></span></header>
				<div class="re-filters">
					<div class="trm-site"></div><div class="trm-from"></div><div class="trm-to"></div>
					<div class="trm-iot"></div><div class="trm-top"></div>
					<button type="button" class="re-refresh">${__("Refresh report")}</button>
				</div>
				<div class="pm-status" role="status" aria-live="polite"></div>
				<div class="pm-results" hidden>
					<section class="re-kpis" aria-label="${__("Risk totals")}"></section>
					<section class="re-panel pm-ranking">
						<div class="re-panel-head"><div><div class="re-eyebrow">${__("OPEN")}</div><h2>${__("Risk ranking")}</h2></div><span class="trm-count"></span></div>
						<div class="re-table-wrap trm-ranking"></div>
					</section>
					<details class="re-formulas re-panel trm-settled-panel">
						<summary>${__("Settled machines")} (<span class="trm-settled-count">0</span>)</summary>
						<p>${__("A settled machine stays off the list until it gets a new Critical or High finding from the day after it was settled. It then comes back on the list, marked as new since settled.")}</p>
						<div class="re-table-wrap trm-settled"></div>
					</details>
				</div>
				<details class="re-formulas re-panel">
					<summary>${__("How machines are ranked")}</summary>
					<dl>
						<div><dt>${__("Findings")}</dt><dd>${__("Each machine is graded with the Machine Report itself, for the same dates and IoT Faults filter, so every severity matches that report.")}</dd></div>
						<div><dt>${__("Order")}</dt><dd>${__("1. High-severity IoT faults: Critical, then High. 2. Paper checks: High, then Medium. 3. Other IoT faults (Medium). Remaining ties go to condition findings, then other Medium findings, then breakdown hours.")}</dd></div>
						<div><dt>${__("Sources")}</dt><dd>${__("IoT: Bell fault codes and idle time. Paper: Pre-Use shifts, diesel against the OEM burn rate, hour meter and lost hours. Condition: breakdowns, open breakdowns, repeat failures and oil samples.")}</dd></div>
						<div><dt>${__("Which machines")}</dt><dd>${__("Submitted plant assets at the site that aren't sold or scrapped. Machines with only Low or OK findings are left out. Results are kept for ten minutes.")}</dd></div>
					</dl>
				</details>
			</div>`).appendTo(this.page.main);

			const controls = [
				["site", "trm-site", { fieldtype: "Link", options: "Location", label: __("Site"), get_query: () => ({ filters: { name: ["not in", HIDDEN_LOCATIONS] } }) }],
				["from_date", "trm-from", { fieldtype: "Date", label: __("From Date") }],
				["to_date", "trm-to", { fieldtype: "Date", label: __("To Date") }],
				["iot_faults", "trm-iot", { fieldtype: "Select", label: __("IoT Faults"), options: "All\nMedium and up\nHigh and up\nCritical" }],
				["show_top", "trm-top", { fieldtype: "Select", label: __("Show Top"), options: "5\n10\n20\n50" }],
			];
			this.controls = {};
			for (const [fieldname, holder, df] of controls) {
				this.controls[fieldname] = frappe.ui.form.make_control({
					parent: this.root.find(`.${holder}`),
					render_input: true,
					df: { ...df, fieldname: `trm_${fieldname}`, onchange: () => this.load() },
				});
			}

			this.root.on("click", ".re-refresh", () => this.load());
			this.root.on("click", "[data-settle]", (event) => {
				event.stopPropagation();
				this.settle($(event.currentTarget).attr("data-settle"));
			});
			this.root.on("click", "[data-put-back]", (event) => {
				event.stopPropagation();
				this.put_back($(event.currentTarget).attr("data-put-back"));
			});
			this.root.on("click", "tr[data-asset]", (event) => this.open($(event.currentTarget).attr("data-asset")));
			this.root.on("keydown", "tr[data-asset]", (event) => {
				if (event.key === "Enter" && event.target === event.currentTarget) {
					this.open($(event.currentTarget).attr("data-asset"));
				}
			});
		}

		async initialize() {
			this.initializing = true;
			const today = frappe.datetime.get_today();
			await this.controls.from_date.set_value(frappe.datetime.add_days(today, -30));
			await this.controls.to_date.set_value(today);
			await this.controls.iot_faults.set_value("Medium and up");
			await this.controls.show_top.set_value("10");
			this.initializing = false;
			this.load();
		}

		filters() {
			const filters = {};
			for (const [fieldname, control] of Object.entries(this.controls)) {
				filters[fieldname] = control.get_value() || "";
			}
			return filters;
		}

		status(text) {
			this.root.find(".pm-status").text(text || "");
		}

		async load() {
			if (this.initializing) {
				return;
			}
			const filters = this.filters();
			const token = ++this.token;
			this.root.find(".pm-results").prop("hidden", true);
			if (!filters.site) {
				this.status(__("Select a site."));
				return;
			}
			if (filters.from_date && filters.to_date && filters.from_date > filters.to_date) {
				this.status(__("From Date must not be later than To Date."));
				return;
			}
			this.status(__("Checking machines at {0}…", [filters.site]));
			try {
				const response = await frappe.call({ method: `${METHOD}.get_top_risk_machines`, args: filters });
				if (token !== this.token) {
					return;
				}
				this.data = response.message;
				this.status("");
				this.render();
			} catch (error) {
				if (token === this.token) {
					this.status(__("Unable to load the machines. Check the filters and try again."));
				}
			}
		}

		render() {
			const { machines, settled, totals, scope } = this.data;
			this.root.find(".re-period").text(`${frappe.datetime.str_to_user(scope.from_date)} — ${frappe.datetime.str_to_user(scope.to_date)}`);
			this.root.find(".re-kpis").html(
				[
					[__("Machines at risk"), totals.at_risk, __("of {0} checked at {1}", [totals.checked, scope.site])],
					[__("High IoT faults"), totals.iot, __("Critical and High, across machines at risk")],
					[__("Paper findings"), totals.paper, __("High, across machines at risk")],
					[__("Settled"), totals.settled, __("Off the list until a new finding")],
				]
					.map(([label, value, note]) => `<div class="re-kpi re-kpi-primary"><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(note)}</small></div>`)
					.join("")
			);
			this.root.find(".trm-count").text(__("Top {0} of {1}", [machines.length, totals.at_risk]));
			this.root.find(".trm-ranking").html(machines.length ? this.ranking_table(machines) : `<div class="re-empty">${__("No machines with Medium or higher findings for these filters.")}</div>`);
			this.root.find(".trm-settled-count").text(settled.length);
			this.root.find(".trm-settled").html(settled.length ? this.settled_table(settled) : `<div class="re-empty">${__("No settled machines at this site.")}</div>`);
			this.root.find(".pm-results").prop("hidden", false);
		}

		ranking_table(machines) {
			const can_settle = frappe.model.can_create("Machine Risk Settlement");
			const rows = machines.map((m) => {
				const notes = [m.asset, m.category, m.has_iot ? "" : __("No IoT data")].filter(Boolean).join(" · ");
				const since = m.since ? `<small>${__("New since settled · from {0}", [esc(frappe.datetime.str_to_user(m.since))])}</small>` : "";
				const iot = m.has_iot ? `${m.iot_critical} / ${m.iot_high}` : "—";
				const [first, ...rest] = m.findings;
				const more = rest.map((f) => f.indicator).concat(m.more_findings ? [__("+{0} more", [m.more_findings])] : []);
				const findings = first ? `<strong>${esc(first.indicator)}</strong><small>${esc(more.join(" · "))}</small>` : "—";
				const action = can_settle ? `<button type="button" class="btn btn-xs btn-default" data-settle="${esc(m.asset)}">${__("Settle")}</button>` : "";
				return `<tr class="${m.rank === 1 ? "pm-first" : ""}" tabindex="0" data-asset="${esc(m.asset)}" title="${__("Open Machine Report")}">
					<td>#${m.rank}</td>
					<td><strong>${esc(m.label)}</strong><small>${esc(notes)}</small>${since}</td>
					<td class="re-highlight">${iot}</td>
					<td class="re-highlight"><strong>${m.paper}</strong><small>${__("{0} medium", [m.paper_medium])}</small></td>
					<td>${m.has_iot ? m.iot_other : "—"}</td><td>${m.condition}</td>
					<td><strong>${m.breakdowns}</strong><small>${esc(m.breakdown_hours)} h</small></td>
					<td>${findings}</td><td><strong>${esc(m.risk)}</strong></td><td>${action}</td></tr>`;
			});
			return `<table class="re-table"><thead><tr>
				<th>#</th><th>${__("Machine")}</th>
				<th class="re-highlight" title="${__("Critical / High IoT faults")}">${__("1. High IoT C / H")}</th>
				<th class="re-highlight" title="${__("High findings from Pre-Use, diesel, hour meter and lost hours")}">${__("2. Paper")}</th>
				<th title="${__("Medium IoT faults")}">${__("3. Other IoT")}</th>
				<th title="${__("High findings from breakdowns and oil samples")}">${__("Condition")}</th>
				<th>${__("Breakdowns")}</th><th>${__("Main findings")}</th><th>${__("Machine Report")}</th><th></th>
			</tr></thead><tbody>${rows.join("")}</tbody></table>`;
		}

		settled_table(settled) {
			const can_put_back = frappe.model.can_write("Machine Risk Settlement");
			const rows = settled.map((s) => {
				const status = s.back ? __("Back on the list: new finding") : __("Quiet since settled");
				const action = can_put_back ? `<button type="button" class="btn btn-xs btn-default" data-put-back="${esc(s.settlement)}">${__("Put back")}</button>` : "";
				return `<tr tabindex="0" data-asset="${esc(s.asset)}" title="${__("Open Machine Report")}">
					<td><strong>${esc(s.label)}</strong><small>${esc(s.asset)}</small></td>
					<td>${esc(s.settled_by_name || s.settled_by)}</td>
					<td>${esc(frappe.datetime.str_to_user(s.settled_on))}</td>
					<td>${esc(s.note)}</td><td>${esc(status)}</td><td>${action}</td></tr>`;
			});
			return `<table class="re-table"><thead><tr>
				<th>${__("Machine")}</th><th>${__("Settled by")}</th><th>${__("Settled on")}</th>
				<th>${__("What was done")}</th><th>${__("Status")}</th><th></th>
			</tr></thead><tbody>${rows.join("")}</tbody></table>`;
		}

		label(asset) {
			const found = [...(this.data.machines || []), ...(this.data.settled || [])].find((m) => m.asset === asset);
			return (found && found.label) || asset;
		}

		open(asset) {
			const { scope } = this.data;
			frappe.route_options = {
				asset,
				from_date: scope.from_date,
				to_date: scope.to_date,
				iot_faults: scope.iot_faults,
			};
			frappe.set_route("query-report", REPORT);
		}

		settle(asset) {
			frappe.prompt(
				[{ fieldname: "note", fieldtype: "Small Text", label: __("What was done"), reqd: 1 }],
				async (values) => {
					await frappe.call({ method: `${METHOD}.settle_machine`, args: { asset, note: values.note }, freeze: true });
					frappe.show_alert({ message: __("{0} settled", [esc(this.label(asset))]), indicator: "green" });
					this.load();
				},
				__("Settle {0}", [esc(this.label(asset))]),
				__("Settle")
			);
		}

		put_back(settlement) {
			const entry = (this.data.settled || []).find((s) => s.settlement === settlement);
			const name = entry ? entry.label : settlement;
			frappe.confirm(__("Put {0} back on the list?", [esc(name)]), async () => {
				await frappe.call({ method: `${METHOD}.put_back_machine`, args: { settlement }, freeze: true });
				frappe.show_alert({ message: __("{0} put back on the list", [esc(name)]), indicator: "green" });
				this.load();
			});
		}
	}

	frappe.pages["top-risk-machines"].on_page_load = (wrapper) => {
		wrapper.top_risk_machines = new TopRiskMachines(wrapper);
	};
})();
