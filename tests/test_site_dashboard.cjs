// Bench-free test for the Site dashboard page script: node --test tests/test_site_dashboard.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const script = path.join(__dirname, "../engineering/engineering/page/site_dashboard/site_dashboard.js");
const css = path.join(__dirname, "../engineering/public/css/engineering.css");

function loadPage() {
	const badge = { html: ({ label, theme, size }) => `<span class="es-badge" data-theme="${theme}" data-size="${size}">${frappe.utils.escape_html(label)}</span>` };
	const frappe = {
		pages: { "site-dashboard": {} },
		ui: { badge },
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

test("overview uses the eng-board components", () => {
	const html = loadPage().markup.overview(data);
	assert.match(html, /class="eng-panel"/);
	assert.match(html, /class="eng-stat-grid eng-stat-grid--4"/);
	assert.match(html, /eng-stat eng-stat--lg eng-stat--bad"><dt>Incidents in period<\/dt><dd>2</);
	assert.match(html, /eng-stat--sm eng-stat--bad"><dt>Daily variance<\/dt><dd>-1\D?000 <small>BCM/);
	assert.match(html, /eng-stat--plain eng-stat--bad"><dt>Availability<\/dt><dd>80%/, "excavators below target");
	assert.match(html, /eng-stat--plain eng-stat--good"><dt>Availability<\/dt><dd>90%/, "dozers above target");
	assert.match(html, /eng-stat eng-stat--muted"><dt>Scratch-free days<\/dt><dd>—</, "missing figures are muted");
	assert.match(html, /class="eng-meter eng-meter--bad" max="100" value="90"/);
	assert.match(html, /eng-panel eng-panel--accent/);
});

test("each series joins its own days and skips the others", () => {
	const days = [
		{ date: "2026-12-10", actual: 5000, target: 10000 },
		{ date: "2026-12-11", actual: 4000, target: 10000, partial: true },
		{ date: "2026-12-12", target: 10000 },
		{ date: "2026-12-13", actual: 6000, target: 10000 },
	];
	const html = loadPage().markup.briefing({ ...data, production_trend: days });
	assert.match(html, /eng-line-chart__series--actual" d="M50 54 L350 44\.8"/);
	assert.match(html, /eng-line-chart__series--partial" d="M150 63\.2"/);
	assert.match(html, /eng-line-chart__series--target" d="M50 8 L150 8 L250 8 L350 8"/);
	assert.equal((html.match(/eng-line-chart__point /g) || []).length, 7, "4 target, 2 actual, 1 partial dots");
	assert.match(html, /<span class="eng-columns__value">—<\/span>/);
});

const fleetData = {
	...data,
	engineering: { ...data.engineering, utilisation_target: 0.75 },
	machines_down: {
		count: 9,
		red: 7,
		red_hours: 72,
		machines: [
			{ machine: "TEST<9>", category: "ADT", reason: " Hose\nOffsite", hours: 96, indicator: "red" },
			{ machine: "TEST-2", category: "Dozer", reason: null, hours: 30, indicator: "yellow" },
		],
	},
	top_risk: {
		critical: 1,
		high: 3,
		machines: [
			{ machine: "TEST-R1", category: "ADT", risk: "Critical", indicator: "red", findings: "Coolant <low>" },
			{ machine: "TEST-R2", category: "ADT", risk: "High", indicator: "red", findings: "Harsh braking" },
		],
	},
	month_outlook: {
		date: "2026-12-06", month_to_date: 340000, month_target: 860000, forecast: 680000,
		days_left: 14, needed_per_day: 37143, daily_target: 34000,
	},
};

test("fleet status shows utilisation against target, machines down, risk and month outlook", () => {
	const html = loadPage().markup.fleetStatus(fleetData);
	assert.match(html, /<h2>Fleet status<\/h2>/);
	assert.match(html, /Targets: availability 85%, utilisation 75%/);
	assert.match(html, /eng-stat--bad"><dt>Utilisation<\/dt><dd>70%/, "excavator utilisation below 75%");
	assert.match(html, /-5 pp against 75%/);
	assert.match(html, /eng-stat--good"><dt>Availability<\/dt><dd>90%/);
	assert.match(html, /9 open breakdowns · 7 down for 72 h or more · 7 more not shown/);
	assert.match(html, /<span class="indicator red"><strong>TEST&lt;9&gt;<\/strong>\s+&nbsp;ADT<\/span>/);
	assert.match(html, /<span class="indicator yellow"><strong>TEST-2<\/strong>/);
	assert.match(html, /data-theme="amber" data-size="lg">30 h</);
	assert.match(html, /eng-note--line" title="Hose">Hose</, "first line of the reason only");
	assert.match(html, /eng-note--line" title="—">—</, "a row without a reason keeps its second line");
	assert.match(html, /data-theme="red" data-size="lg">4 days</);
	assert.match(html, /1 critical · 3 high/);
	assert.match(html, /data-theme="red" data-size="lg">Critical</);
	assert.match(html, /data-theme="amber" data-size="lg">High</);
	assert.match(html, /<span class="indicator red"><strong>TEST-R2<\/strong>/, "dot uses the Machine Report colour");
	assert.match(html, /eng-note eng-note--line" title="Coolant &lt;low&gt;">Coolant &lt;low&gt;</);
	const lists = html.match(/<ol class="eng-rank-list">[\s\S]*?<\/ol>/g);
	const shape = (list) => list.replace(/>[^<]*</g, "><").replace(/data-theme="\w+"/g, "").replace(/title="[^"]*"/g, "");
	assert.equal(lists.length, 2);
	assert.equal(shape(lists[0]).split("<li>")[1], shape(lists[1]).split("<li>")[1], "down and risk rows have the same structure");
	assert.equal((html.match(/<h4>[^<]+<\/h4><div class="eng-stat-grid eng-stat-grid--2">/g) || []).length, 3,
		"availability and utilisation side by side in each fleet card");
	assert.match(html, /eng-stat--bad"><dt>Needed per day<\/dt><dd>37\D?143 <small>BCM/);
	assert.match(html, /eng-stat--bad"><dt>Month forecast<\/dt>/);
	assert.doesNotMatch(html, /style=/);
});

test("fleet status without data says so", () => {
	const html = loadPage().markup.fleetStatus({ engineering: {} });
	assert.match(html, /Breakdown records are unavailable\./);
	assert.match(html, /Top Risk Machines is unavailable\./);
	assert.match(html, /No month-to-date production is available\./);
	const none = loadPage().markup.fleetStatus({ ...fleetData, machines_down: { count: 0, red: 0, machines: [] },
		top_risk: { critical: 0, high: 0, machines: [] } });
	assert.match(none, /No open breakdowns\./);
	assert.match(none, /No machines at high or critical risk\./);
});

test("values are escaped", () => {
	const page = loadPage();
	assert.match(page.markup.overview(data), /&lt;b&gt;Shutdown&lt;\/b&gt;/);
	assert.match(page.markup.briefing(data), /EX&lt;01&gt;/);
	assert.doesNotMatch(page.markup.briefing(data), /EX<01>/);
});

test("briefing flags fleet groups below target and draws the trend", () => {
	const html = loadPage().markup.briefing(data);
	assert.match(html, /eng-stat--flag eng-stat--bad"><dt>Fleet groups below availability target<\/dt><dd>1 of 2</);
	assert.match(html, /eng-stat--flag eng-stat--bad"><dt>Excavators<\/dt><dd>-5 pp</);
	assert.match(html, /eng-stat--flag eng-stat--good"><dt>Dozers<\/dt><dd>\+5 pp</);
	assert.equal((html.match(/<li title=/g) || []).length, 2, "one label per day");
	assert.match(html, /<svg viewBox="0 0 200 100" preserveAspectRatio="none">/);
	assert.match(html, /eng-line-chart__series--target" d="M50 8 L150 8"/, "target on every day, at the top");
	assert.match(html, /eng-line-chart__series--actual" d="M50 12\.6"/, "actual on complete days only");
	assert.match(html, /eng-line-chart__series--partial" d="M150 17\.2"/, "partial on partial days only");
	assert.match(html, /eng-line-chart__point--partial" d="M150 17\.2 h0"/);
	assert.match(html, /class="eng-rank-list"/);
});

test("no inline styles or old classes; components live in engineering.css", () => {
	const page = loadPage();
	const source = fs.readFileSync(script, "utf8");
	assert.doesNotMatch(source, /style=|\.css\(|\.style\./);
	assert.doesNotMatch(source, /class="site-dashboard/);
	for (const html of [page.markup.overview(data), page.markup.briefing(data)]) {
		assert.doesNotMatch(html, /style=/);
	}
	const sheet = fs.readFileSync(css, "utf8");
	for (const name of ["eng-board", "eng-stack", "eng-panel", "eng-stat", "eng-meter", "eng-columns", "eng-line-chart", "eng-rank-list", "eng-text--bad", "eng-text--warn"]) {
		assert.match(sheet, new RegExp(`\\.${name}\\b`), name);
	}
	assert.doesNotMatch(sheet, /\.site-dashboard/);
	assert.match(sheet, /\.eng-board \.es-badge\[data-theme="red"\] \{\s+--c-fill: var\(--eng-bad-bg\);\s+--c-fg: var\(--eng-bad\);/,
		"red pills use the same colours as the red flag tiles");
	const board = sheet.split("Engineering board")[1].split("/* Machine Report")[0];
	assert.doesNotMatch(board, /#[0-9a-f]{3,6}\b|rgba?\(|hsla?\(/i, "colours come from Frappe variables only");
});
