// Bench-free test for the Site Condition Monitoring report script: node --test tests/test_site_condition_monitoring.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

// A stand-in jQuery: records delegated click handlers on the report wrapper.
function fakeJquery(handlers) {
	const element = (attrs = {}) => ({ attr: (name) => attrs[name] });
	const $ = (target) => {
		if (target && target.__element) {
			return element(target.attrs);
		}
		const chain = {
			off: () => chain,
			on: (event, selector, handler) => {
				handlers[`${event} ${selector}`] = handler;
				return chain;
			},
		};
		return chain;
	};
	return $;
}

function loadReport({ canSettle = true } = {}) {
	const calls = [];
	const dialogs = [];
	const handlers = {};
	const frappe = {
		query_reports: {},
		datetime: {
			get_today: () => "2026-12-11",
			add_days: (day, days) => (day === "2026-12-11" && days === -30 ? "2026-11-11" : "?"),
		},
		utils: {
			escape_html: (text) =>
				String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"),
		},
		model: { can_create: () => canSettle, can_write: () => canSettle, can_read: () => canSettle },
		call: async (options) => {
			calls.push({ method: options.method.split(".").pop(), args: options.args });
			return { message: "MRS-00003" };
		},
		prompt: (fields, callback, title, label) => dialogs.push({ fields, callback, title, label }),
		confirm: (message, callback) => dialogs.push({ message, callback }),
		show_alert: () => {},
	};
	const source = fs.readFileSync("engineering/engineering/report/site_condition_monitoring/site_condition_monitoring.js", "utf8");
	const __ = (text, values = []) => text.replace(/\{(\d+)\}/g, (_, i) => values[i]);
	const context = vm.createContext({ frappe, __, $: fakeJquery(handlers) });
	frappe.provide = (name) => (context[name] = context[name] || {});
	frappe.require = async () => {};
	vm.runInContext(fs.readFileSync("engineering/public/js/fault_tickets.js", "utf8"), context);
	vm.runInContext(source, context);
	const definition = frappe.query_reports["Site Condition Monitoring"];
	const format = (fieldname, data, value = data[fieldname]) =>
		definition.formatter(value, 0, { fieldname }, data, (v) => String(v ?? ""));
	return { definition, calls, dialogs, handlers, format, context };
}

const settle = () => new Promise((resolve) => setImmediate(resolve));

const RANKED = {
	asset: "TEST-ADT-01",
	machine_name: "Test Truck 1",
	risk: "Critical",
	iot: "High",
	iot_level: "High",
	status: "",
	settlement: "",
	report_url: "/app/query-report/Machine%20Condition%20Monitoring?asset=TEST-ADT-01&from_date=2026-11-11",
};
const SETTLED = {
	asset: "TEST-<DOZ>-01",
	iot: "",
	iot_level: "",
	risk: "Settled",
	status: "Settled 01 Dec by Test User",
	settlement: "MRS-00001",
	report_url: "/app/query-report/Machine%20Condition%20Monitoring?asset=TEST-DOZ-01",
};

test("filters, defaults and only Site required", () => {
	const { definition } = loadReport();
	assert.deepEqual(
		Array.from(definition.filters, (f) => f.fieldname),
		["site", "from_date", "to_date", "iot_faults", "risk_level", "show_top", "show_settled"]
	);
	assert.deepEqual(
		Array.from(definition.filters.filter((f) => f.reqd), (f) => f.fieldname),
		["site"]
	);
	const defaults = Object.fromEntries(definition.filters.map((f) => [f.fieldname, f.default]));
	assert.equal(defaults.from_date, "2026-11-11");
	assert.equal(defaults.iot_faults, "Medium and up");
	assert.equal(defaults.risk_level, "High and up");
	assert.equal(defaults.show_top, "All");
	assert.equal(defaults.show_settled, 0);
});

test("machine is a button that opens Machine Condition Monitoring; Report and IoT levels use Frappe's indicator pills", () => {
	const { format } = loadReport();
	assert.equal(
		format("asset", RANKED),
		'<a class="btn btn-xs btn-default" href="/app/query-report/Machine%20Condition%20Monitoring?asset=TEST-ADT-01&amp;from_date=2026-11-11" target="_blank" rel="noopener" title="Test Truck 1 · Open Machine Condition Monitoring">TEST-ADT-01 ↗</a>'
	);
	assert.equal(format("risk", RANKED), '<span class="indicator-pill red">Critical</span>');
	assert.equal(format("iot", RANKED), '<span class="indicator-pill red">High</span>');
	assert.equal(format("iot", { ...RANKED, iot: "Medium", iot_level: "Medium" }), '<span class="indicator-pill orange">Medium</span>');
	// No IoT data or no faults: plain text.
	assert.equal(format("iot", { ...RANKED, iot: "No IoT data", iot_level: "" }), "No IoT data");
	assert.equal(format("risk", SETTLED), '<span class="indicator-pill gray">Settled</span>');
	// Anything that isn't a desk link stays plain text.
	assert.equal(format("asset", { ...RANKED, report_url: "https://example.com" }), "TEST-ADT-01");
});

test("Settle and Put back are Frappe's small buttons only, escaped, with no inline styles", () => {
	const { format } = loadReport();
	assert.equal(
		format("status", RANKED),
		'<button type="button" class="btn btn-xs btn-default" data-settle="TEST-ADT-01">Settle</button>'
	);
	// A machine back on the list keeps "new finding since" in the button's tooltip.
	assert.equal(
		format("status", { ...RANKED, status: "New finding since 02 Dec" }),
		'<button type="button" class="btn btn-xs btn-default" data-settle="TEST-ADT-01" title="New finding since 02 Dec">Settle</button>'
	);
	const settled = format("status", SETTLED);
	assert.equal(
		settled,
		'<button type="button" class="btn btn-xs btn-default" data-put-back="MRS-00001" data-asset="TEST-&lt;DOZ&gt;-01" title="Settled 01 Dec by Test User">Put back</button>'
	);
	// Settled by its faults being handled: no record to put back, and nothing to settle.
	assert.equal(format("status", { ...SETTLED, settlement: "" }), "Settled 01 Dec by Test User");
	for (const html of [settled, format("status", RANKED), format("asset", RANKED), format("risk", RANKED)]) {
		assert.doesNotMatch(html, /style=/);
	}
});

test("settled rows leave Breakdowns and Breakdown Hrs empty", () => {
	const { format } = loadReport();
	assert.equal(format("breakdown_hours", SETTLED, undefined), "");
	assert.equal(format("breakdowns", SETTLED, undefined), "");
	assert.equal(format("breakdowns", { ...SETTLED, settlement: "" }, undefined), "");
	assert.equal(format("breakdown_hours", { ...RANKED, breakdown_hours: 22 }), "22");
});

test("no buttons without permission", () => {
	const { format } = loadReport({ canSettle: false });
	assert.equal(format("status", RANKED), "");
	assert.equal(format("status", SETTLED), "Settled 01 Dec by Test User");
});

test("Settle asks for a note, saves it and refreshes the report", async () => {
	const { definition, calls, dialogs, handlers } = loadReport();
	let refreshes = 0;
	definition.onload({ page: { wrapper: {} }, get_filter_value: () => "Test Site", refresh: () => (refreshes += 1) });
	handlers["click.top_risk [data-settle]"]({
		preventDefault() {},
		currentTarget: { __element: true, attrs: { "data-settle": "TEST-ADT-01" } },
	});
	assert.equal(dialogs[0].title, "Settle TEST-ADT-01");
	assert.equal(dialogs[0].fields[0].reqd, 1);
	await dialogs[0].callback({ note: "Cooling fan replaced" });
	await settle();
	assert.deepEqual(JSON.parse(JSON.stringify(calls)), [
		{ method: "settle_machine", args: { asset: "TEST-ADT-01", note: "Cooling fan replaced" } },
	]);
	assert.equal(refreshes, 1);
});

test("Put back confirms, reopens the settlement and refreshes", async () => {
	const { definition, calls, dialogs, handlers } = loadReport();
	let refreshes = 0;
	definition.onload({ page: { wrapper: {} }, get_filter_value: () => "Test Site", refresh: () => (refreshes += 1) });
	handlers["click.top_risk [data-put-back]"]({
		preventDefault() {},
		currentTarget: { __element: true, attrs: { "data-put-back": "MRS-00001", "data-asset": "TEST-DOZ-01" } },
	});
	assert.equal(dialogs[0].message, "Put TEST-DOZ-01 back on the list?");
	await dialogs[0].callback();
	await settle();
	assert.deepEqual(JSON.parse(JSON.stringify(calls)), [
		{ method: "put_back_machine", args: { settlement: "MRS-00001" } },
	]);
	assert.equal(refreshes, 1);
});

test("the site starts on the Site Dashboard's site, unless a link gave one", async () => {
	const { definition, context } = loadReport();
	const calls = [];
	context.frappe.call = async (options) => {
		calls.push(options.method.split(".").pop());
		return { message: "Test Dashboard Site" };
	};
	const report = (site) => ({
		page: { wrapper: {} },
		filters: [],
		values: { site },
		get_filter_value(name) {
			return this.values[name];
		},
		set_filter_value(name, value) {
			this.values[name] = value;
		},
	});
	const opened = report("");
	definition.onload(opened);
	await settle();
	assert.deepEqual(calls, ["get_default_site"]);
	assert.equal(opened.values.site, "Test Dashboard Site");
	const linked = report("Test Site");
	definition.onload(linked);
	await settle();
	assert.equal(calls.length, 1);
	assert.equal(linked.values.site, "Test Site");
});

// A filter whose wrapper records its classes, like a jQuery element.
function fakeFilter() {
	const classes = new Set(["frappe-control", "col-md-2"]);
	const $wrapper = {
		removeClass: (name) => (name.split(" ").forEach((c) => classes.delete(c)), $wrapper),
		addClass: (name) => (name.split(" ").forEach((c) => classes.add(c)), $wrapper),
	};
	return { $wrapper, classes };
}

test("filters sit on one row on wide screens and two per row on narrow ones", () => {
	const { definition } = loadReport();
	const filters = [fakeFilter(), fakeFilter()];
	definition.onload({ page: { wrapper: {} }, filters, get_filter_value: () => "Test Site", refresh: () => {} });
	for (const filter of filters) {
		assert.deepEqual([...filter.classes].sort(), ["col-6", "col-lg", "frappe-control"]);
	}
});

// Report rows with their ticket-able fault codes, in ranking order.
const FAULT_ROWS = [
	{
		asset: "TEST-ADT-01",
		category: "ADT",
		faults: [
			{ fault_code: "2.2", indicator: "Harsh braking", severity: "High", detail: "CCU 2.2" },
			{ fault_code: "1.1", indicator: "Coolant <low>", severity: "Critical", detail: "ECU 1.1", ticket: "TEST-MSR-1", ticket_status: "Open" },
			{ fault_code: "7.7", indicator: "Dismissed one", severity: "Critical", detail: "ECU 7.7", dismissed: { by: "Test User" } },
		],
	},
	{
		asset: "TEST-ADT-02",
		category: "ADT",
		faults: [
			{ fault_code: "3.3", indicator: "Oil pressure", severity: "Critical", detail: "ECU 3.3" },
			{ fault_code: "4.4", indicator: "Park brake", severity: "High", detail: "CCU 4.4" },
			{ fault_code: "5.5", indicator: "Turbo", severity: "High", detail: "CCU 5.5" },
			{ fault_code: "6.6", indicator: "Idle", severity: "High", detail: "CCU 6.6" },
		],
	},
	{ asset: "TEST-SETTLED", category: "ADT", risk: "Settled" },
];

async function topRiskPage() {
	const loaded = loadReport();
	const report = {
		data: FAULT_ROWS,
		filters: [],
		page: { wrapper: {} },
		get_filter_value: (name) => (name === "site" ? "Test Site" : ""),
		refresh: () => {},
		$report_message: {
			content: "",
			shown: false,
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
		},
	};
	return { ...loaded, report };
}

test("top 5 fault tickets after the recipients card: Critical first, then in ranking order", async () => {
	const { definition, report } = await topRiskPage();
	await definition.after_refresh(report);
	const panel = report.$report_message;
	assert.equal(panel.shown, true);
	assert.match(panel.content, /Top 5 Fault Tickets<\/b> · Test Site/);
	assert.match(panel.content, /<div class="row"><div class="col-12 col-lg-6 mb-2">\s*<div class="alert alert-info/);
	const names = [...panel.content.matchAll(/<b class="mr-2">([^<]*)<\/b>/g)].map((m) => m[1]);
	assert.deepEqual(names, [
		"TEST-ADT-01 · Coolant &lt;low&gt;",
		"TEST-ADT-02 · Oil pressure",
		"TEST-ADT-01 · Harsh braking",
		"TEST-ADT-02 · Park brake",
		"TEST-ADT-02 · Turbo",
	]);
	assert.match(panel.content, /Ticket open/);
});

test("a top fault card's button acts on that machine and site", async () => {
	const { definition, report, handlers, context } = await topRiskPage();
	const pressed = [];
	context.engineering.fault_tickets.act = (action, fault) => pressed.push({ action, fault });
	definition.onload(report);
	await definition.after_refresh(report);
	handlers["click.top_risk [data-fault-action]"]({
		currentTarget: { __element: true, attrs: { "data-fault": "1", "data-fault-action": "open" } },
	});
	assert.equal(pressed.length, 1);
	assert.equal(pressed[0].action, "open");
	const { asset, asset_category, site, fault_code } = pressed[0].fault;
	assert.deepEqual({ asset, asset_category, site, fault_code }, {
		asset: "TEST-ADT-02",
		asset_category: "ADT",
		site: "Test Site",
		fault_code: "3.3",
	});
});
