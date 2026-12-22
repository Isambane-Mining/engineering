// Bench-free test for the Machine Condition Monitoring report script: node --test tests/test_machine_condition_monitoring.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

const ASSETS = {
	"TEST-ADT-01": { location: "Test Site", asset_category: "ADT", item_code: "Test Truck" },
	"TEST-DOZ-01": { location: "Duplicate Assets", asset_category: "Dozer", item_code: "Test Dozer" },
	"TEST-TOP-01": { location: "Other Site", asset_category: "ADT", item_code: "Test Truck" },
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
		// Site Condition Monitoring's answers: the Site Dashboard's site and each site's top machine.
		xcall: async (method, args) => {
			frappe.xcalls.push(method.split(".").pop());
			return method.endsWith("get_default_site") ? "Test Site" : `TOP OF ${args.site}`;
		},
		xcalls: [],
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
		"engineering/engineering/report/machine_condition_monitoring/machine_condition_monitoring.js",
		"utf8"
	);
	vm.runInContext(source, context);
	const definition = frappe.query_reports["Machine Condition Monitoring"];
	return {
		frappe,
		definition,
		tickets: context.engineering.fault_tickets,
		filter: (name) => definition.filters.find((f) => f.fieldname === name),
	};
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
	// The asset of another site is cleared and the new site's top machine is opened.
	assert.equal(report.values.asset, "TOP OF Other Site");
	assert.equal(report.refreshes, 2);

	const kept = fakeReport(definition, { asset: "TEST-ADT-01", asset_category: "ADT" });
	await filter("asset_category").on_change(kept);
	assert.equal(kept.values.asset, "TEST-ADT-01");
	assert.equal(kept.refreshes, 0);
});

test("opens on the Site Dashboard's site and its top machine, unless a link gave a machine", async () => {
	const { frappe, definition } = loadReport();
	const report = fakeReport(definition, {});
	report.filters = [];
	report.page = { wrapper: { on() {} } };
	definition.onload(report);
	for (let i = 0; i < 4; i += 1) await settle();
	assert.deepEqual(frappe.xcalls, ["get_default_site", "get_top_machine"]);
	assert.equal(report.values.site, "Test Site");
	assert.equal(report.values.asset, "TOP OF Test Site");

	frappe.xcalls.length = 0;
	const linked = fakeReport(definition, { asset: "TEST-ADT-01" });
	linked.filters = [];
	linked.page = { wrapper: { on() {} } };
	definition.onload(linked);
	await settle();
	assert.deepEqual(frappe.xcalls, []);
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
	const dismissed = { severity: "Critical", dismissed: { by: "Test User", note: "<i>Sensor</i>" } };
	const pill = definition.formatter("x", 0, column, dismissed, plain);
	assert.ok(pill.startsWith('<span class="indicator-pill gray" title="Test User: &lt;i&gt;'));
	assert.ok(pill.endsWith(">Dismissed</span>"));
	const old = definition.formatter("x", 0, column, { severity: "Critical", old: true }, plain);
	assert.match(old, /^<span class="indicator-pill gray" title="Over 3 months old[^"]*">Critical<\/span>$/);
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
		ticket_opened_by: "Test Foreman",
		ticket_opened_at: "2026-12-09 06:20:00",
		fault_since: "2026-12-09 05:00:00",
		seen_by: [{ by: "Test Supervisor", at: "2026-12-09 07:45:00" }],
	},
	{
		section: "IoT",
		indicator: "Engine overspeed",
		severity: "Critical",
		fault_code: "200.2",
		dismissed: { by: "Test Foreman", on: "2026-12-09 08:00:00", note: "Sensor" },
	},
	{ section: "IoT", indicator: "Detorque", severity: "Medium", fault_code: "300.1" },
	{ section: "Condition", indicator: "Breakdowns", severity: "High" },
];

// Runs the report once with FAULTS and returns a way to press a fault card's button.
async function runReport(data = FAULTS, { allowed = true } = {}) {
	const { frappe, definition } = loadReport();
	const calls = { new_doc: [], alerts: [], xcall: [], prompts: [], routes: [] };
	frappe.datetime.now_datetime = () => "2026-12-10 09:00:00";
	frappe.datetime.str_to_user = (at) => at;
	frappe.session = { user_fullname: "Test User" };
	frappe.model = { can_create: () => allowed, can_read: () => allowed };
	frappe.xcall = async (method, args) => calls.xcall.push({ method, args }) === 1;
	frappe.new_doc = (doctype, values) => calls.new_doc.push({ doctype, values });
	frappe.prompt = (fields, callback, title, label) => calls.prompts.push({ fields, callback, title, label });
	frappe.set_route = (...route) => calls.routes.push(route);
	frappe.show_alert = (alert) => calls.alerts.push(alert);
	const report = fakeReport(definition, { asset: "TEST-ADT-01", asset_category: "ADT", site: "Test Site" });
	report.data = structuredClone(data);
	report.$report_message = fakeElement();
	report.page = { wrapper: fakeElement() };
	report.filters = [fakeFilter()];
	definition.onload(report);
	await definition.after_refresh(report);
	const press = (index, action) =>
		report.page.wrapper.handlers[0]({ currentTarget: { dataset: { fault: String(index), faultAction: action } } });
	return { report, calls, press, panel: report.$report_message };
}

test("fault cards show on the page with only High and Critical fault codes, escaped", async () => {
	const { panel, calls } = await runReport();
	// Opening the machine logs one view, from the newest unattended fault, and the cards show it.
	assert.deepEqual(JSON.parse(JSON.stringify(calls.xcall)), [
		{
			method: "engineering.engineering.report.machine_condition_monitoring.machine_condition_monitoring.log_seen",
			args: { asset: "TEST-ADT-01", since: "2026-12-09 05:00:00" },
		},
	]);
	assert.match(panel.content, /Seen by Test User</);
	assert.match(panel.content, /Seen by Test Supervisor, Test User</);
	assert.equal(panel.shown, true);
	assert.match(panel.content, /Fault Tickets<\/b> · TEST-ADT-01 · ADT · Test Site/);
	// The recipients card comes first, in the info colour, then the fault cards.
	assert.match(panel.content, /<div class="row"><div class="col-12 col-lg-6 mb-2">\s*<div class="alert alert-info h-100 mb-0">\s*<b>Risk Alert Recipients<\/b>/);
	assert.match(panel.content, /href="\/app\/risk-alert-recipients">Edit recipients</);
	assert.match(panel.content, /<div class="col-12 col-lg-6 mb-2">\s*<div class="border rounded p-3 h-100">/);
	assert.doesNotMatch(panel.content, /list-group|role="button"|style=/);
	assert.match(panel.content, /Coolant &lt;low&gt;/);
	assert.match(panel.content, /Harsh braking/);
	assert.match(panel.content, /No ticket/);
	assert.match(panel.content, /Ticket open/);
	assert.match(panel.content, /TEST-MSR-1 · opened by Test Foreman 2026-12-09 06:20:00/);
	// Each card: Dismiss, then Open ticket without a ticket or View ticket with one.
	assert.match(panel.content, /btn btn-xs btn-default mr-2" data-fault-action="dismiss" data-fault="0">Dismiss</);
	assert.match(panel.content, /btn btn-xs btn-primary mr-2" data-fault-action="open" data-fault="0">Open ticket</);
	assert.match(panel.content, /data-fault-action="view" data-fault="1">View ticket</);
	// Dismissed faults, Medium ones and other sections get no card.
	assert.doesNotMatch(panel.content, /Engine overspeed|Detorque|Breakdowns/);
	assert.match((await runReport([])).panel.content, /No High or Critical faults to ticket/);
});

test("Open ticket opens a new MSR with the machine, site and fault filled in", async () => {
	const { calls, press } = await runReport();
	press(0, "open");
	const { doctype, values } = calls.new_doc[0];
	assert.equal(doctype, "Mechanical Service Report");
	assert.deepEqual(JSON.parse(JSON.stringify(values)), {
		site: "Test Site",
		service_date: "2026-12-10",
		asset: "TEST-ADT-01",
		fault_code: "100.1",
		priority: "Critical",
		service_breakdown: "Breakdown",
		breakdown_reason: "Cooling System",
		description_of_breakdown: "[100.1] Coolant <low>\nECU 100.1",
	});
});

test("a bad oil result gets a card, Critical first, and opens an inspection with the lab's advice", async () => {
	const oil = { section: "Condition", indicator: "Oil: Engine", severity: "Critical", fault_code: "OIL ENGINE",
		detail: "taken 01 Nov 2026 · Drain", ticket_text: "Oil: Engine\nSample 7 of 01 Nov 2026, status 4: Drain and flush." };
	const high = { ...FAULTS[0], severity: "High" };
	const { calls, press, panel } = await runReport([high, oil]);
	assert.ok(panel.content.indexOf("Oil: Engine") < panel.content.indexOf("Coolant"));
	press(0, "open");
	const { values } = calls.new_doc[0];
	assert.equal(values.fault_code, "OIL ENGINE");
	assert.equal(values.service_breakdown, "Inspection");
	assert.equal(values.breakdown_reason, "Oil Sample Feedback");
	assert.equal(values.description_of_breakdown, "Oil: Engine\nSample 7 of 01 Nov 2026, status 4: Drain and flush.");

	const deviation = { ...oil, indicator: "Deviation: Hooter", fault_code: "DEV Test-1", ticket_text: "Hooter not working" };
	const opened = await runReport([deviation]);
	opened.press(0, "open");
	assert.equal(opened.calls.new_doc[0].values.service_breakdown, "Breakdown");
	assert.equal(opened.calls.new_doc[0].values.breakdown_reason, "Pre-Use Inspection");
	assert.equal(opened.calls.new_doc[0].values.description_of_breakdown, "Hooter not working");
});

test("a fault opens its MSR under the system group its name points to", () => {
	const { tickets } = loadReport();
	const group = (indicator) => tickets.fault_group({ indicator });
	assert.equal(group("Harsh Braking Detected"), "Operator Behaviour");
	assert.equal(group("Park Brake Burnout Event Detected"), "Brakes");
	assert.equal(group("Coolant Level too Low (Red Warning Lamp!)"), "Cooling System");
	assert.equal(group("Engine Oil Pressure Very Low"), "Engine Oil");
	assert.equal(group("Transmission oil level is BELOW the allowable limit"), "Transmission");
	assert.equal(group("Turbo spin-down interrupted"), "Other");
	// Every group is an option of the MSR's Breakdown / Maintenance field.
	const msr = JSON.parse(
		fs.readFileSync(
			"engineering/engineering/doctype/mechanical_service_report/mechanical_service_report.json",
			"utf8"
		)
	);
	const options = msr.fields.find((f) => f.fieldname === "breakdown_reason").options.split("\n");
	for (const [name] of tickets.FAULT_GROUPS) {
		assert.ok(options.includes(name), name);
	}
});

test("Dismiss asks why, saves the dismissal and refreshes, also with an open ticket", async () => {
	const { calls, press, report } = await runReport();
	press(1, "dismiss");
	const prompt = calls.prompts[0];
	assert.equal(prompt.fields[0].reqd, 1);
	assert.equal(prompt.label, "Dismiss");
	await prompt.callback({ note: "Sensor fault" });
	assert.deepEqual(JSON.parse(JSON.stringify(calls.xcall.at(-1))), {
		method: "engineering.engineering.report.machine_condition_monitoring.machine_condition_monitoring.dismiss_fault",
		args: { asset: "TEST-ADT-01", fault_code: "18032.31", note: "Sensor fault" },
	});
	assert.equal(report.refreshes, 1);
	press(1, "view");
	assert.deepEqual(calls.routes, [["Form", "Mechanical Service Report", "TEST-MSR-1"]]);
});

test("no card buttons without permission", async () => {
	const { panel } = await runReport(FAULTS, { allowed: false });
	assert.doesNotMatch(panel.content, /data-fault-action="(dismiss|open)"|Risk Alert Recipients/);
	assert.match(panel.content, /data-fault-action="view"/);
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
