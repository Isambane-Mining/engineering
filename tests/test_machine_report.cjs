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
	const source = fs.readFileSync(
		"engineering/engineering/report/machine_report/machine_report.js",
		"utf8"
	);
	vm.runInNewContext(source, { frappe, __: (text) => text });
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
