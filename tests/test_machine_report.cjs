// Bench-free test for the Machine Report form script: node --test tests/test_machine_report.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

const ASSETS = {
	"TEST-ADT-01": { location: "Test Site", asset_category: "ADT", item_code: "Test Truck" },
	"TEST-DOZ-01": { location: "Duplicate Assets", asset_category: "Dozer", item_code: "Test Dozer" },
};

// A stand-in for frappe.query_report: holds filter values, records refreshes and,
// like Frappe, calls a filter's on_change when its value is set.
function fakeReport(definition, values = {}) {
	const report = {
		values: { ...values },
		refreshes: 0,
		get_filter_value(fieldname) {
			return this.values[fieldname];
		},
		async set_filter_value(fieldname, value) {
			const changes = typeof fieldname === "string" ? { [fieldname]: value } : fieldname;
			Object.assign(this.values, changes);
			for (const name of Object.keys(changes)) {
				const filter = definition.filters.find((f) => f.fieldname === name);
				await filter.on_change(this);
			}
		},
		refresh() {
			this.refreshes += 1;
		},
	};
	return report;
}

function loadReport() {
	const frappe = {
		query_reports: {},
		datetime: {
			get_today: () => "2026-12-10",
			add_days: (day, days) => (day === "2026-12-10" && days === -30 ? "2026-11-10" : "?"),
		},
		db: { get_value: async (doctype, name) => ({ message: ASSETS[name] || {} }) },
		utils: {
			escape_html: (text) =>
				String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"),
		},
	};
	const context = vm.createContext({ frappe, __: (text) => text });
	frappe.provide = (name) => (context[name] = context[name] || {});
	frappe.require = async () => {};
	vm.runInContext(fs.readFileSync("engineering/public/js/fault_tickets.js", "utf8"), context);
	const source = fs.readFileSync(
		"engineering/engineering/report/machine_report/machine_report.js",
		"utf8"
	);
	vm.runInContext(source, context);
	const definition = frappe.query_reports["Machine Report"];
	return { frappe, definition, filter: (name) => definition.filters.find((f) => f.fieldname === name) };
}

const plain = (value) => String(value ?? "");
const settle = () => new Promise((resolve) => setImmediate(resolve));

test("filter order, defaults and only Asset required", () => {
	// Arrays from the vm context: copy them so deepEqual compares values only.
	const { definition } = loadReport();
	assert.deepEqual(
		Array.from(definition.filters, (f) => f.fieldname),
		["site", "asset_category", "item_code", "asset", "from_date", "to_date", "iot_faults"]
	);
	assert.deepEqual(
		Array.from(definition.filters.filter((f) => f.reqd), (f) => f.fieldname),
		["asset"]
	);
	const byName = Object.fromEntries(definition.filters.map((f) => [f.fieldname, f]));
	assert.equal(byName.from_date.default, "2026-11-10");
	assert.equal(byName.to_date.default, "2026-12-10");
	assert.equal(byName.iot_faults.default, "Medium and up");
	assert.equal(byName.asset.default, undefined);
});

test("asset dropdown follows site, category and item code", () => {
	const { frappe, filter } = loadReport();
	frappe.query_report = fakeReport({ filters: [] }, { site: "Test Site", item_code: "Test Truck" });
	const query = filter("asset").get_query().filters;
	assert.equal(query.docstatus, 1);
	assert.equal(query.location, "Test Site");
	assert.equal(query.item_code, "Test Truck");
	assert.equal(query.asset_category[0], "in");
	frappe.query_report.values.asset_category = "ADT";
	assert.equal(filter("asset").get_query().filters.asset_category, "ADT");
});

test("narrowing filters never run the report and clear a mismatched asset", async () => {
	const { definition, filter } = loadReport();
	const report = fakeReport(definition, { asset: "TEST-ADT-01", site: "Other Site" });
	await filter("site").on_change(report);
	await settle();
	assert.equal(report.values.asset, "");
	assert.equal(report.refreshes, 1); // only from clearing the asset

	const kept = fakeReport(definition, { asset: "TEST-ADT-01", asset_category: "ADT" });
	await filter("asset_category").on_change(kept);
	assert.equal(kept.values.asset, "TEST-ADT-01");
	assert.equal(kept.refreshes, 0);
});

test("picking an asset fills empty filters and runs once", async () => {
	const { definition, filter } = loadReport();
	const report = fakeReport(definition, { asset: "TEST-ADT-01", asset_category: "ADT" });
	await filter("asset").on_change(report);
	await settle();
	assert.equal(report.values.site, "Test Site");
	assert.equal(report.values.item_code, "Test Truck");
	assert.equal(report.refreshes, 1);
});

test("pseudo-locations are not filled in as a site", async () => {
	const { definition, filter } = loadReport();
	const report = fakeReport(definition, { asset: "TEST-DOZ-01" });
	await filter("asset").on_change(report);
	assert.equal(report.values.site, undefined);
	assert.equal(report.values.asset_category, "Dozer");
});

test("severity column becomes an escaped indicator pill", () => {
	const { definition } = loadReport();
	const column = { fieldname: "severity" };
	assert.equal(
		definition.formatter("Critical", 0, column, { severity: "Critical" }, plain),
		'<span class="indicator-pill red">Critical</span>'
	);
	assert.equal(
		definition.formatter("x", 0, column, { severity: "No data" }, plain),
		'<span class="indicator-pill gray">No data</span>'
	);
	assert.ok(definition.formatter("x", 0, column, { severity: "<b>" }, plain).includes("&lt;b&gt;"));
	assert.equal(definition.formatter("3.0 h", 0, { fieldname: "value" }, { severity: "High" }, plain), "3.0 h");
});

test("Read from column links to the source records", () => {
	const { definition } = loadReport();
	const column = { fieldname: "source" };
	const data = { source: "Asset Repair & <co>", source_url: "/app/plant-breakdown-or-maintenance?asset=A" };
	assert.equal(
		definition.formatter("x", 0, column, data, plain),
		'<a class="btn btn-xs btn-default" href="/app/plant-breakdown-or-maintenance?asset=A" target="_blank" rel="noopener" title="Open the records behind this row">Asset Repair &amp; &lt;co&gt; ↗</a>'
	);
	assert.equal(
		definition.formatter("Bell Results", 0, column, { source: "Bell Results", source_url: "https://x.example" }, plain),
		"Bell Results"
	);
});

// A stand-in for frappe.ui.Dialog: keeps the fields and the two actions.
function fakeDialog(dialogs) {
	return class {
		constructor(options) {
			this.options = options;
			this.field = Object.fromEntries(options.fields.map((df) => [df.fieldname, df]));
			dialogs.push(this);
		}
		set_primary_action(label, action) {
			this.primary = { label, action };
		}
		set_secondary_action_label(label) {
			this.secondary_label = label;
		}
		set_secondary_action(action) {
			this.secondary = action;
		}
		show() {
			this.shown = true;
		}
		hide() {
			this.shown = false;
		}
	};
}

// A stand-in for a jQuery element: keeps its html, shown state and click handlers.
function fakeElement() {
	return {
		content: "",
		shown: false,
		handlers: [],
		html(content) {
			this.content = content;
			return this;
		},
		empty() {
			this.content = "";
			return this;
		},
		show() {
			this.shown = true;
			return this;
		},
		hide() {
			this.shown = false;
			return this;
		},
		on(event, selector, handler) {
			this.handlers.push(handler);
		},
	};
}

// A filter whose wrapper records its classes, like a jQuery element.
function fakeFilter() {
	const classes = new Set(["frappe-control", "col-md-2"]);
	const $wrapper = {
		removeClass: (name) => (name.split(" ").forEach((c) => classes.delete(c)), $wrapper),
		addClass: (name) => (name.split(" ").forEach((c) => classes.add(c)), $wrapper),
	};
	return { $wrapper, classes };
}

const FAULTS = [
	{
		section: "IoT",
		indicator: "Coolant <low>",
		detail: "ECU 100.1",
		severity: "Critical",
		fault_code: "100.1",
		fault_since: "2026-12-08 22:00:00",
		seen_by: [],
	},
	{
		section: "IoT",
		indicator: "Harsh braking",
		severity: "High",
		fault_code: "18032.31",
		ticket: "TEST-MSR-1",
		ticket_status: "Open",
		ticket_assigned_to: "Engineering Foreman",
		ticket_opened_by: "Test Foreman",
		ticket_opened_at: "2026-12-09 06:20:00",
		fault_since: "2026-12-09 05:00:00",
		seen_by: [{ by: "Test Supervisor", at: "2026-12-09 07:45:00" }],
	},
	{ section: "IoT", indicator: "Detorque", severity: "Medium", fault_code: "300.1" },
	{ section: "Condition", indicator: "Breakdowns", severity: "High" },
];

// Runs the report once with FAULTS and returns a way to tap a fault card.
async function runReport(data = FAULTS) {
	const { frappe, definition } = loadReport();
	const dialogs = [];
	const calls = { new_doc: [], set_value: [], alerts: [], xcall: [] };
	frappe.ui = { Dialog: fakeDialog(dialogs) };
	frappe.datetime.now_datetime = () => "2026-12-10 09:00:00";
	frappe.datetime.str_to_user = (at) => at;
	frappe.session = { user_fullname: "Test User" };
	frappe.xcall = async (method, args) => calls.xcall.push({ method, args }) === 1;
	frappe.new_doc = (doctype, values) => calls.new_doc.push({ doctype, values });
	frappe.db.set_value = async (doctype, name, values) => calls.set_value.push({ doctype, name, values });
	frappe.show_alert = (alert) => calls.alerts.push(alert);
	frappe.msgprint = (message) => calls.alerts.push(message);
	const report = fakeReport(definition, { asset: "TEST-ADT-01", asset_category: "ADT", site: "Test Site" });
	report.data = structuredClone(data);
	report.$report_message = fakeElement();
	report.page = { wrapper: fakeElement() };
	report.filters = [fakeFilter()];
	definition.onload(report);
	await definition.after_refresh(report);
	const tap = (index) => {
		report.page.wrapper.handlers[0]({ currentTarget: { dataset: { fault: String(index) } } });
		return dialogs.at(-1);
	};
	return { report, calls, tap, panel: report.$report_message };
}

test("fault cards show on the page with only High and Critical fault codes, escaped", async () => {
	const { panel, calls } = await runReport();
	// Opening the machine logs one view, from the newest unattended fault, and the cards show it.
	assert.deepEqual(JSON.parse(JSON.stringify(calls.xcall)), [
		{
			method: "engineering.engineering.report.machine_report.machine_report.log_seen",
			args: { asset: "TEST-ADT-01", since: "2026-12-09 05:00:00" },
		},
	]);
	assert.match(panel.content, /Seen by Test User</);
	assert.match(panel.content, /Seen by Test Supervisor, Test User</);
	assert.equal(panel.shown, true);
	assert.match(panel.content, /Fault Tickets<\/b> · TEST-ADT-01 · ADT · Test Site/);
	assert.match(panel.content, /<div class="row">\s*<div class="col-12 col-lg-6 mb-2">\s*<div role="button" tabindex="0" class="border rounded p-3 h-100" data-fault="0">/);
	assert.doesNotMatch(panel.content, /list-group/);
	assert.match(panel.content, /Coolant &lt;low&gt;/);
	assert.match(panel.content, /Harsh braking/);
	assert.match(panel.content, /No ticket/);
	assert.match(panel.content, /Ticket open/);
	assert.doesNotMatch(panel.content, /Detorque|Breakdowns/);
	assert.match((await runReport([])).panel.content, /No High or Critical fault codes/);
});

test("tapping a fault without a ticket opens a new MSR with the fault filled in", async () => {
	const { calls, tap } = await runReport();
	const dialog = tap(0);
	assert.equal(dialog.shown, true);
	assert.equal(dialog.field.fault.default, "Coolant <low>");
	assert.equal(dialog.field.action_taken.hidden, 1);
	assert.equal(dialog.secondary, undefined);
	assert.equal(dialog.primary.label, "Create Ticket");
	dialog.primary.action({ assigned_to: "Engineering Plant Manager" });
	const { doctype, values } = calls.new_doc[0];
	assert.equal(doctype, "Mechanical Service Report");
	assert.equal(values.asset, "TEST-ADT-01");
	assert.equal(values.site, "Test Site");
	assert.equal(values.service_breakdown, "Breakdown");
	assert.equal(
		values.description_of_breakdown,
		"[100.1] Coolant <low>\nPriority: Critical\nAssigned to: Engineering Plant Manager"
	);
	assert.equal(dialog.shown, false);
});

test("an open ticket needs the action taken before it closes", async () => {
	const { calls, tap, report } = await runReport();
	const dialog = tap(1);
	assert.equal(dialog.primary.label, "Close Ticket");
	assert.equal(dialog.secondary_label, "Print");
	assert.equal(dialog.field.assigned_to.default, "Engineering Foreman");
	assert.equal(dialog.field.assigned_to.read_only, 1);
	assert.match(dialog.field.history.options, /Opened by Test Foreman · 2026-12-09 06:20:00/);
	assert.match(dialog.field.history.options, /Seen by Test Supervisor 2026-12-09 07:45:00, Test User 2026-12-10 09:00:00/);
	await dialog.primary.action({ action_taken: "  " });
	assert.equal(calls.set_value.length, 0);
	await dialog.primary.action({ action_taken: "Checked the brakes" });
	await settle();
	assert.deepEqual(JSON.parse(JSON.stringify(calls.set_value[0])), {
		doctype: "Mechanical Service Report",
		name: "TEST-MSR-1",
		values: { description_of_work_done: "Checked the brakes", end_time: "2026-12-10 09:00:00" },
	});
	assert.equal(report.refreshes, 1);
});

test("no fault panel before an asset is picked", async () => {
	const { report, panel } = await runReport();
	report.values.asset = "";
	await loadReport().definition.after_refresh(report);
	assert.equal(panel.shown, false);
});

test("filters sit on one row on wide screens and two per row on narrow ones", async () => {
	const { report } = await runReport();
	assert.deepEqual([...report.filters[0].classes].sort(), ["col-6", "col-lg", "frappe-control"]);
});
