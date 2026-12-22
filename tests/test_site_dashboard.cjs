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
	safety: { lti_free_days: 120, scratch_free_days: 30, incidents: 2 },
	production: { actual: 9000, target: 10000, variance: -1000, achievement: 90, date: "2026-12-13",
		bcm_per_hour: 1800, bcm_per_hour_target: 1900 },
	diesel: { litres: 60000, bcm: 300000, cap: 0.2, green_limit: 0.8, amber_limit: 1.2 },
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

// The <svg> bar (.eng-bar) with this fill width, in this tone; target is the tick's x, or none.
const barPattern = (tone, width, target) => new RegExp(`<svg class="eng-bar eng-tone--${tone}"[^>]*>\\s*`
	+ `<rect class="eng-bar__track"[^>]*></rect>\\s*(?:<svg[^>]*>[\\s\\S]*?eng-bar__ahead[\\s\\S]*?</svg>)?<svg width="${width}" overflow="visible">\\s*`
	+ `<rect class="eng-bar__fill"[^>]*></rect>\\s*<rect class="eng-bar__gap" x="100%"[^>]*></rect></svg>`
	+ (target ? `<line class="eng-bar__target" x1="${target}" x2="${target}"` : "</svg>"));

test("overview: tinted tiles, graded values and bars with target ticks", () => {
	const html = loadPage().markup.overview(data);
	assert.match(html, /eng-stat eng-stat--lg eng-stat--tint eng-stat--good"><dt>LTI-free days<\/dt><dd>120</);
	assert.match(html, /eng-stat eng-stat--lg eng-stat--tint eng-stat--bad"><dt>Incidents in period<\/dt><dd>2</);
	assert.match(html, /eng-stat--tint eng-stat--good"><dt>Scratch-free days<\/dt><dd>30</);
	assert.match(html, /eng-stat eng-stat--muted"><dt>LTIFR<\/dt><dd>—</, "missing figures are muted");
	assert.match(html, /eng-stat--sm eng-stat--warn"><dt>Average BCM\/h<\/dt><dd>1\D?800 <small>target 1\D?900</,
		"BCM/h within 10% of the plan's target is amber");
	assert.match(html, /eng-stat--lg eng-stat--warn"><dt>Target achievement<\/dt><dd>90%</, "90% is within 10% of target");
	assert.match(html, /eng-stat--sm eng-stat--warn"><dt>Daily variance<\/dt><dd>-1\D?000 <small>BCM/);
	assert.match(html, barPattern("warn", "90%", "100%"), "daily actual against the daily target");
	assert.match(html, /<span class="eng-measure__label">Availability<\/span>\s*<strong class="eng-measure__value eng-text--warn">80%<\/strong><span class="eng-measure__gap eng-text--warn">-5 pp/,
		"5 pp below target is amber");
	assert.match(html, barPattern("warn", "80%", "85%"));
	assert.match(html, /eng-text--good">90%<\/strong><span class="eng-measure__gap eng-text--good">\+5 pp/);
	assert.match(html, /eng-text--neutral">70%<\/strong>\s*<svg class="eng-bar eng-tone--neutral"/, "no utilisation target: no grade");
	assert.match(html, /eng-measure__value eng-text--muted">—<\/strong>\s*<\/div>/, "no figure: no bar");
	assert.match(html, /<div class="eng-stat eng-stat--group eng-tone--excavators"><h4 class="eng-swatch">Excavators<\/h4>\s*<div class="eng-stat-grid eng-stat-grid--1">/,
		"group colour on each card, measures stacked in the overview");
	assert.match(html, /data-theme="gray"[^>]*>30 machines</);
	assert.match(html, /eng-icon eng-icon--green"><svg class="icon icon-sm" aria-hidden="true">\s*<use href="#icon-shield-check">/);
	assert.match(html, /eng-panel eng-panel--accent/);
});

test("safety: LTIFR against its target, marked when it is the company's", () => {
	const page = loadPage();
	const site = page.markup.overview({ ...data, safety: { ltifr: 2.55, ltifr_target: 2.2, ltifr_scope: "site" } });
	assert.match(site, /eng-stat--tint eng-stat--bad"><dt>LTIFR<\/dt><dd>2[.,]55 <small>target 2[.,]2<\/small>/);
	const company = page.markup.overview({ ...data, safety: { ltifr: 0.45, ltifr_target: 1.39, ltifr_scope: "company" } });
	assert.match(company, /eng-stat--tint eng-stat--good"><dt>LTIFR<\/dt><dd>0[.,]45 <small>target 1[.,]39 · company<\/small>/);
});

test("diesel cap: L/BCM graded by the tracker's limits, the green limit as the tick", () => {
	const page = loadPage();
	const html = page.markup.overview(data);
	assert.match(html, /eng-stat--tint eng-stat--good"><dt>Diesel cap<\/dt><dd>0[.,]2 <small>L\/BCM/);
	assert.match(html, /<dt>Diesel issued<\/dt><dd>60\D?000 <small>L</);
	assert.match(html, barPattern("good", "16.7%", "66.7%"), "scale to the amber limit, tick at green");
	assert.doesNotMatch(html, /Working hours/);
	const tone = (cap) => page.markup.overview({ ...data, diesel: { ...data.diesel, cap } })
		.match(/eng-stat--(\w+)"><dt>Diesel cap/)[1];
	assert.deepEqual([tone(0.8), tone(1.0), tone(1.5)], ["good", "warn", "bad"]);
	assert.match(page.markup.overview({ ...data, diesel: null }), /Diesel figures are unavailable/);
});

test("trends: a line per fleet group with gaps, a dashed target, a hover title per day", () => {
	const page = loadPage();
	const engineering = {
		availability_target: 0.85,
		utilisation_target: 0.75,
		fleet_days: {
			excavators: [
				{ date: "2026-12-01", availability: 0.9, utilisation: 0.5, breakdown_hours: 10 },
				{ date: "2026-12-02", availability: null, utilisation: 0.6, breakdown_hours: 30 },
				{ date: "2026-12-03", availability: 0.8, utilisation: 0.7, breakdown_hours: 0 },
			],
			dozers: [{ date: "2026-12-03", availability: 0.6, utilisation: 0.4, breakdown_hours: 12 }],
		},
	};
	const days = [
		{ date: "2026-12-01", actual: 9000, target: 10000, to_date: 9000 },
		{ date: "2026-12-02", target: null },
		{ date: "2026-12-03", actual: 11000, target: 10000, to_date: 20000 },
	];
	const html = page.markup.trends({ ...data, production_trend: days, engineering });
	assert.match(html, /<h3>Production per day<\/h3>/);
	assert.equal((html.match(/<svg class="eng-column /g) || []).length, 2, "every day of the period, gaps skipped");
	// Availability: the excavator line breaks on the missing day, so two single points; dozers one point.
	assert.match(html, /<polyline class="eng-line eng-tone--excavators"\s+points="0,10 0,10"/);
	assert.match(html, /<polyline class="eng-line eng-tone--excavators"\s+points="100,20 100,20"/);
	assert.match(html, /<polyline class="eng-line eng-tone--dozers"\s+points="100,40 100,40"/);
	assert.match(html, /<polyline class="eng-line-chart__target"\s+points="0,15 50,15 100,15"/, "85% target");
	assert.match(html, /<polyline class="eng-line eng-tone--excavators"\s+points="0,50 50,40 100,30"/, "utilisation unbroken");
	assert.match(html, /<title>user:2026-12-02\nExcavators: —\nDozers: —\nTarget: 85%<\/title>/);
	assert.match(html, /eng-legend__item eng-tone--excavators">Excavators <strong>80%<\/strong>/, "latest figure in the key");
	assert.match(html, /<ol class="eng-line-chart__axis" aria-hidden="true"><li>30 h<\/li><li>15 h<\/li><li>0 h<\/li>/,
		"hours scale up to a round top");
	// Month to date against the daily targets added up; the day without a target carries the last one.
	assert.match(html, /<polyline class="eng-line-chart__target"\s+points="0,66.7 50,33.3 100,0"/);
	assert.match(html, /<polyline class="eng-line eng-tone--info"\s+points="0,70 0,70"/);
	assert.match(html, /<li>30K BCM<\/li><li>15K BCM<\/li><li>0 BCM<\/li>/);
	const week = Array.from({ length: 9 }, (_, index) => ({ date: `2026-12-0${index + 1}`, actual: 1, target: 1 }));
	assert.equal((page.markup.briefing({ ...data, production_trend: week }).match(/<svg class="eng-column /g) || []).length, 7,
		"the briefing keeps the last seven days");
	assert.match(page.markup.trends({ ...data, engineering: {} }), /No daily figures are available/);
});

test("month bar: to date, forecast behind it and the target tick, keyed by three figures", () => {
	const production = { ...data.production, month_to_date: 300, month_forecast: 800, month_target: 1000 };
	const html = loadPage().markup.overview({ ...data, production });
	assert.match(html, /<div class="eng-month eng-tone--bad">/, "forecast 80% of target is red");
	assert.match(html, /eng-stat--key-fill"><dt>Month to date<\/dt><dd>300 /);
	assert.match(html, /eng-stat--key-ahead eng-stat--bad"><dt>Month forecast<\/dt><dd>800 /);
	assert.match(html, /eng-stat--key-target"><dt>Month target<\/dt><dd>1\D?000 /);
	assert.match(html, /<svg width="80%" overflow="visible">\s*<rect class="eng-bar__ahead"/);
	assert.match(html, barPattern("bad", "30%", "100%"));
});

test("trend columns: graded colour, partial lighter, target tick per day, gaps skipped", () => {
	const days = [
		{ date: "2026-12-10", actual: 5000, target: 10000 },
		{ date: "2026-12-11", actual: 9500, target: 10000, partial: true },
		{ date: "2026-12-12", target: 10000 },
		{ date: "2026-12-13", actual: 10000, target: 10000 },
	];
	const html = loadPage().markup.briefing({ ...data, production_trend: days });
	assert.match(html, /<svg class="eng-column eng-tone--bad"\s+x="5%" y="54%" width="15%" height="46%">/);
	assert.match(html, /<svg class="eng-column eng-tone--warn eng-column--partial"\s+x="30%" y="12\.6%" width="15%" height="87\.4%">/);
	assert.match(html, /<svg class="eng-column eng-tone--good"\s+x="80%" y="8%"/);
	assert.equal((html.match(/<svg class="eng-column /g) || []).length, 3, "no column for a day without an actual");
	assert.equal((html.match(/eng-column-chart__target/g) || []).length, 4, "a target tick on every day");
	assert.match(html, /eng-column-chart__target" x1="2\.5%"\s+x2="22\.5%" y1="8%" y2="8%"/);
	assert.match(html, /<span class="eng-columns__value">—<\/span>/);
	assert.match(html, /eng-legend__item--partial">Partial</);
	assert.doesNotMatch(loadPage().markup.briefing({ ...data, production_trend: [days[0]] }), /eng-legend__item--partial/,
		"partial is only in the legend when a day is partial");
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

test("fleet status: graded cards, down and risk lists with pills, bars and chips, month outlook", () => {
	const html = loadPage().markup.fleetStatus(fleetData);
	assert.doesNotMatch(html, /<h2>/, "the view's name is on its button, not repeated as a heading");
	assert.match(html, /eng-stat-grid eng-stat-grid--2/, "availability and utilisation side by side");
	assert.match(html, /eng-text--warn">70%<\/strong><span class="eng-measure__gap eng-text--warn">-5 pp</, "utilisation 5 pp below 75% is amber");
	assert.match(html, barPattern("warn", "70%", "75%"));
	assert.match(html, /eng-text--bad">60%<\/strong><span class="eng-measure__gap eng-text--bad">-15 pp</, "15 pp below is red");
	assert.match(html, /data-theme="gray"[^>]*>9 open</);
	assert.match(html, /data-theme="red"[^>]*>7 ≥ 72 h</);
	assert.match(html, /data-theme="gray"[^>]*>\+7 not shown</);
	assert.match(html, /<li class="eng-line-row"><span class="eng-line-row__machine"><strong>TEST&lt;9&gt;<\/strong>\s+<span class="eng-swatch eng-tone--adts">ADT<\/span><\/span>/);
	assert.match(html, /<span class="eng-swatch eng-tone--dozers">Dozer<\/span>/);
	assert.match(html, /<svg class="eng-bar eng-tone--bad" height="14"[\s\S]*?<svg width="100%"[\s\S]*?<\/svg><\/svg><strong>4 d<\/strong>/,
		"longest down is the full bar, the time at its end");
	assert.match(html, /<svg class="eng-bar eng-tone--warn" height="14"[\s\S]*?<svg width="31\.3%"[\s\S]*?<strong>30 h<\/strong>/, "30 h of 96 h");
	assert.match(html, /eng-note--line" title="Hose">Hose</, "first line of the reason only");
	assert.match(html, /eng-note--line" title="—">—</, "a row without a reason keeps its note");
	assert.doesNotMatch(html, /class="indicator/, "no dot: the bar and pill carry the colour");
	assert.match(html, /data-theme="red"[^>]*>1 critical</);
	assert.match(html, /data-theme="amber"[^>]*>3 high</);
	assert.match(html, /<span class="eng-line-row__measure"><span class="es-badge" data-theme="red"[^>]*>Critical<\/span><\/span>/);
	assert.match(html, /<span class="eng-line-row__measure"><span class="es-badge" data-theme="amber"[^>]*>High<\/span><\/span>/);
	assert.match(html, /<span class="eng-chips"><span class="eng-chip" title="Coolant &lt;low&gt;">Coolant &lt;low&gt;<\/span><\/span>/);
	const rows = html.match(/<li class="eng-line-row">[\s\S]*?<\/li>/g);
	assert.equal(rows.length, 4);
	assert.ok(rows.every((row) => /^<li class="eng-line-row"><span class="eng-line-row__machine">[\s\S]*<\/span><span class="eng-line-row__measure">[\s\S]*<\/span><span class="eng-(note|chips)/.test(row)),
		"down and risk rows have the same three columns on one line");
	assert.match(html, /eng-stat--tint eng-stat--warn"><dt>Needed per day<\/dt><dd>37\D?143 <small>BCM/,
		"needing up to 10% more than the daily target is amber");
	const far = loadPage().markup.fleetStatus({ ...fleetData, month_outlook: { ...fleetData.month_outlook, needed_per_day: 87000 } });
	assert.match(far, /eng-stat--tint eng-stat--bad"><dt>Needed per day</);
	assert.match(html, /eng-stat--tint eng-stat--info"><dt>Days left<\/dt><dd>14</);
	assert.match(html, /<div class="eng-month eng-tone--bad">/);
	assert.doesNotMatch(html, /style=/);
});

test("risk findings: only the top one, then +n for the rest", () => {
	const long = "Engine Oil Pressure Very Low: Engine Oil Pressure Data Valid";
	const machine = (findings) => ({ ...fleetData, top_risk: { ...fleetData.top_risk,
		machines: [{ ...fleetData.top_risk.machines[0], findings }] } });
	const page = loadPage();
	let html = page.markup.fleetStatus(machine(`${long} · Harsh braking · Breakdowns · +1 more`));
	assert.match(html, new RegExp(`<span class="eng-chip" title="${long}">Engine Oil Pressure Very Low: Engine Oil Pressu…</span><span class="eng-chip eng-chip--more">\\+3</span></span>`));
	assert.doesNotMatch(html, /title="Harsh braking"/, "two named findings left over plus the report's +1 more: +3");
	html = page.markup.fleetStatus(machine("Harsh braking · Breakdowns"));
	assert.match(html, /title="Harsh braking">Harsh braking<\/span><span class="eng-chip eng-chip--more">\+1</);
	html = page.markup.fleetStatus(machine("Harsh braking"));
	assert.doesNotMatch(html, /eng-chip--more/, "one finding: no +n");
});

test("fleet status without data says so", () => {
	const html = loadPage().markup.fleetStatus({ engineering: {} });
	assert.match(html, /Breakdown records are unavailable\./);
	assert.match(html, /Site Condition Monitoring is unavailable\./);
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

test("briefing names the groups below target and grades each against it", () => {
	const html = loadPage().markup.briefing(data);
	assert.match(html, /eng-stat--tint eng-stat--bad"><dt>Below availability target<\/dt><dd>Excavators</);
	assert.match(html, /eng-stat--tint eng-stat--bad"><dt>Top breakdown driver<\/dt><dd>EX&lt;01&gt; <small>13 h/);
	assert.match(html, /eng-stat--tint eng-stat--warn"><dt>Daily BCM gap<\/dt><dd>-1\D?000 /);
	assert.match(html, /<div class="eng-stat eng-stat--tint eng-stat--warn"><div class="eng-measure">\s*<span class="eng-measure__label eng-swatch eng-tone--excavators">Excavators/);
	assert.match(html, /<div class="eng-stat eng-stat--tint eng-stat--good"><div class="eng-measure">\s*<span class="eng-measure__label eng-swatch eng-tone--dozers">Dozers/);
	assert.ok(html.indexOf("tone--excavators\">Excavators") < html.indexOf("tone--dozers\">Dozers"), "lowest availability first");
	const none = loadPage().markup.briefing({ ...data, engineering: { ...data.engineering, excavators: { availability: 0.9 } } });
	assert.match(none, /eng-stat--tint eng-stat--good"><dt>Below availability target<\/dt><dd>None</);
	assert.match(html, /<svg class="eng-bar eng-tone--other"/, "breakdown bar in its group colour; unknown category is grey");
});

test("categories map to their fleet group colour", () => {
	const machines = ["ADT's", "Excavators", "dozer", "Lightning Plant"].map((category, index) =>
		({ machine: `T${index}`, category, reason: "", hours: 10, indicator: "green" }));
	const html = loadPage().markup.fleetStatus({ ...fleetData, machines_down: { count: 4, red: 0, red_hours: 72, machines } });
	assert.match(html, /eng-tone--adts">ADT&#39;s|eng-tone--adts">ADT's/);
	assert.match(html, /eng-tone--excavators">Excavators</);
	assert.match(html, /eng-tone--dozers">dozer</);
	assert.match(html, /eng-tone--other">Lightning Plant</);
	assert.match(html, /data-theme="gray"[^>]*>0 ≥ 72 h</, "no long breakdowns: grey pill");
});

test("no inline styles or old classes; components live in engineering.css", () => {
	const page = loadPage();
	const source = fs.readFileSync(script, "utf8");
	assert.doesNotMatch(source, /style=|\.css\(|\.style\./);
	assert.doesNotMatch(source, /class="site-dashboard|eng-meter|<progress/);
	for (const html of [page.markup.overview(data), page.markup.briefing(data)]) {
		assert.doesNotMatch(html, /style=/);
	}
	const sheet = fs.readFileSync(css, "utf8");
	for (const name of ["eng-board", "eng-stack", "eng-panel", "eng-stat", "eng-bar", "eng-bar__gap", "eng-bar__target",
		"eng-column-chart", "eng-columns", "eng-rank-list", "eng-swatch", "eng-icon", "eng-chips", "eng-tone--adts",
		"eng-text--bad", "eng-text--warn"]) {
		assert.match(sheet, new RegExp(`\\.${name}\\b`), name);
	}
	assert.doesNotMatch(sheet, /\.site-dashboard/);
	assert.match(sheet, /\.eng-board \.es-badge\[data-theme="red"\] \{\s+--c-fill: var\(--eng-bad-bg\);\s+--c-fg: var\(--eng-bad\);/,
		"red pills use the same colours as the red tiles");
	assert.match(sheet, /\[data-theme="dark"\] \.eng-board \{[^}]*--eng-bad: var\(--red-300\);/, "lighter status colours in dark mode");
	const board = sheet.split("Engineering board")[1].split("/* Machine Condition Monitoring")[0];
	assert.doesNotMatch(board, /#[0-9a-f]{3,6}\b|rgba?\(|hsla?\(/i, "colours come from Frappe variables only");
});
