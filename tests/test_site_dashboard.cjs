// Bench-free test for the Site dashboard page script: node --test tests/test_site_dashboard.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = path.join(__dirname, "../engineering/engineering/page/site_dashboard/site_dashboard.js");
const css = path.join(__dirname, "../engineering/public/css/engineering.css");

function loadPage() {
	const frappe = {
		pages: { "site-dashboard": {} },
		datetime: { str_to_user: (value) => `user:${value}` },
		utils: {
			escape_html: (text) =>
				String(text)
					.replace(/&/g, "&amp;")
					.replace(/</g, "&lt;")
					.replace(/>/g, "&gt;")
					.replace(/"/g, "&quot;"),
		},
	};
	const __ = (text, args = []) => text.replace(/\{(\d+)\}/g, (_, index) => args[index]);
	vm.runInNewContext(fs.readFileSync(script, "utf8"), { frappe, __, Intl, Number, Math, String, Date });
	return frappe.pages["site-dashboard"];
}

const data = {
	through_date: "2026-12-13",
	safety: { lti_free_days: 120, incidents: 2 },
	production: { actual: 9000, target: 10000, variance: -1000, achievement: 90, date: "2026-12-13" },
	engineering: {
		availability_target: 0.85,
		excavators: { availability: 0.8, utilisation: 0.7 },
		dozers: { availability: 0.9, utilisation: 0.6 },
		adts: {},
		reporting_fleet: 30,
		top_breakdowns: [{ fleet: "EX<01>", category: "Hydraulics", hours: 12.5 }],
	},
	announcement_title: "<b>Shutdown</b>",
	announcement_message: "Plant off Friday",
	production_trend: [
		{ date: "2026-12-12", actual: 9500, target: 10000 },
		{ date: "2026-12-13", actual: 9000, target: 10000, partial: true },
	],
};

test("page script registers its hooks", () => {
	const page = loadPage();
	assert.equal(typeof page.on_page_load, "function");
	assert.equal(typeof page.on_page_show, "function");
});

test("overview uses Frappe summary cards, cards and tables", () => {
	const html = loadPage().markup.overview(data);
	assert.match(html, /class="report-summary"/);
	assert.match(html, /class="summary-item"/);
	assert.match(html, /class="frappe-card"/);
	assert.match(html, /class="table table-bordered"/);
	assert.match(html, /summary-value red">2</, "incidents are red");
	assert.match(html, /summary-value red">-1\D?000 BCM/, "negative variance is red");
	assert.match(html, /text-danger">80%/, "excavators below target");
	assert.match(html, /text-success">90%/, "dozers above target");
	assert.match(html, /summary-value text-muted">—/, "missing figures are muted");
});

test("values are escaped", () => {
	const page = loadPage();
	assert.match(page.markup.overview(data), /&lt;b&gt;Shutdown&lt;\/b&gt;/);
	assert.match(page.markup.briefing(data), /EX&lt;01&gt;/);
	assert.doesNotMatch(page.markup.briefing(data), /EX<01>/);
});

test("briefing flags fleet groups below target and lists breakdowns", () => {
	const html = loadPage().markup.briefing(data);
	assert.match(html, /summary-value red">1 of 2</);
	assert.match(html, /summary-value red">-5 pp</);
	assert.match(html, /summary-value green">\+5 pp</);
	assert.match(html, /data-trend-chart/);
	assert.match(html, /\* partial snapshot/);
});

test("trend chart config marks partial days", () => {
	const config = loadPage().markup.trendChart(data.production_trend);
	assert.equal(config.type, "bar");
	assert.equal(config.data.labels.length, 2);
	assert.ok(config.data.labels[1].endsWith(" *"));
	assert.ok(!config.data.labels[0].endsWith(" *"));
	assert.deepEqual(config.data.datasets[0].values, [9500, 9000]);
	assert.deepEqual(config.data.datasets[1].values, [10000, 10000]);
});

test("no inline styles, own colours or old classes", () => {
	const page = loadPage();
	const source = fs.readFileSync(script, "utf8");
	assert.doesNotMatch(source, /style=|\.css\(|\.style\./);
	assert.doesNotMatch(source, /site-dashboard__/);
	for (const html of [page.markup.overview(data), page.markup.briefing(data)]) {
		assert.doesNotMatch(html, /style=/);
	}
	const block = fs.readFileSync(css, "utf8").split("/* Engineering Desk: Site dashboard */")[1].split("/* Machine Report")[0];
	assert.doesNotMatch(block, /#[0-9a-f]{3,6}\b|gradient|!important|--board-/i);
});
