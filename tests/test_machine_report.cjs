// Bench-free test for the Machine Report form script: node --test tests/test_machine_report.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

function loadReport() {
	const frappe = {
		query_reports: {},
		datetime: { get_today: () => "2026-12-06" },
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
	return frappe.query_reports["Machine Report"];
}

const plain = (value) => String(value ?? "");

test("filters require an asset and default to Medium severity", () => {
	const report = loadReport();
	const byName = Object.fromEntries(report.filters.map((f) => [f.fieldname, f]));
	assert.equal(byName.asset.reqd, 1);
	assert.equal(byName.min_severity.default, "Medium");
	assert.equal(byName.shift_date.default, "2026-12-06");
});

test("severity column becomes an indicator pill", () => {
	const report = loadReport();
	const column = { fieldname: "severity" };
	assert.equal(
		report.formatter("Critical", 0, column, { severity: "Critical" }, plain),
		'<span class="indicator-pill red">Critical</span>'
	);
	assert.equal(
		report.formatter("Watch", 0, column, { severity: "Watch" }, plain),
		'<span class="indicator-pill orange">Watch</span>'
	);
	assert.equal(
		report.formatter("No data", 0, column, { severity: "No data" }, plain),
		'<span class="indicator-pill gray">No data</span>'
	);
});

test("severity text is escaped and other columns are untouched", () => {
	const report = loadReport();
	const pill = report.formatter("x", 0, { fieldname: "severity" }, { severity: "<b>" }, plain);
	assert.ok(pill.includes("&lt;b&gt;"));
	assert.equal(report.formatter("3.0 h", 0, { fieldname: "value" }, { severity: "High" }, plain), "3.0 h");
});
