// Browser test for the Top Risk Machines page script: node --test tests/test_top_risk_machines.cjs
// Runs the page in headless Chromium with a stand-in frappe. No site, no API calls; data is made up.
const assert = require("node:assert/strict");
const path = require("node:path");
const test = require("node:test");

const root = path.resolve(__dirname, "..");

function load(names) {
	for (const name of names) {
		try {
			return require(name);
		} catch (error) {
			if (error.code !== "MODULE_NOT_FOUND") throw error;
		}
	}
	throw new Error(`Install one of: ${names.join(", ")}`);
}

const { chromium } = load([
	"playwright",
	"playwright-core",
	path.resolve(root, "../raven/node_modules/playwright"),
]);
const jquery = (() => {
	for (const candidate of [path.resolve(root, "../frappe/node_modules/jquery/dist/jquery.js"), "jquery/dist/jquery.js"]) {
		try {
			return require.resolve(candidate);
		} catch (error) {
			// try the next one
		}
	}
	throw new Error("jQuery not found");
})();

const RESULT = {
	machines: [
		{
			rank: 1, asset: "TEST-ADT-01", label: "Test <ADT> 1", category: "ADT", critical: 2, high: 3, medium: 1,
			iot_critical: 2, iot_high: 1, iot_other: 3, paper: 1, paper_medium: 2, condition_critical: 0, condition: 1, breakdowns: 4, breakdown_hours: 30.5,
			findings: [{ indicator: "Engine overheat", severity: "Critical" }, { indicator: "Diesel vs benchmark", severity: "High" }],
			more_findings: 2, risk: "Critical", has_iot: true, since: null,
		},
		{
			rank: 2, asset: "TEST-DOZ-01", label: "Test Dozer", category: "Dozer", critical: 0, high: 2, medium: 0,
			iot_critical: 0, iot_high: 0, iot_other: 0, paper: 2, paper_medium: 0, condition_critical: 0, condition: 0, breakdowns: 1, breakdown_hours: 3,
			findings: [{ indicator: "Meter readings", severity: "High" }], more_findings: 0,
			risk: "High", has_iot: false, since: "2026-12-02",
		},
	],
	settled: [
		{ settlement: "MRS-00001", asset: "TEST-DOZ-01", label: "Test Dozer", settled_on: "2026-12-01 09:30:00", settled_by: "tester@example.com", settled_by_name: "Test User", note: "Hose replaced", back: true },
		{ settlement: "MRS-00002", asset: "TEST-ADT-09", label: "Test ADT 9", settled_on: "2026-12-05 10:00:00", settled_by: "tester@example.com", settled_by_name: "Test User", note: "Sensor fixed", back: false },
	],
	totals: { checked: 9, at_risk: 2, iot: 3, paper: 3, settled: 1 },
	scope: { site: "Test Site", from_date: "2026-11-11", to_date: "2026-12-11", iot_faults: "Medium and up", show_top: 10 },
};

async function openPage({ canSettle = true } = {}) {
	const browser = await chromium.launch({ headless: true, executablePath: process.env.CHROME_PATH || undefined });
	const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
	const errors = [];
	page.on("pageerror", (error) => errors.push(error.message));
	await page.setContent('<html><body><div id="wrapper"></div></body></html>');
	await page.addScriptTag({ path: jquery });
	await page.addStyleTag({ path: path.join(root, "engineering/public/css/engineering.css") });
	await page.evaluate(
		({ result, canSettle }) => {
			window.calls = [];
			window.prompts = [];
			window.routes = [];
			window.frappe = {
				pages: { "top-risk-machines": {} },
				datetime: {
					get_today: () => "2026-12-11",
					add_days: (day, days) => (day === "2026-12-11" && days === -30 ? "2026-11-11" : "?"),
					str_to_user: (value) => String(value || "").slice(0, 10).split("-").reverse().join("-"),
				},
				utils: {
					escape_html: (text) => String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;"),
				},
				model: { can_create: () => canSettle, can_write: () => canSettle },
				ui: {
					make_app_page: ({ parent }) => ({ main: $(parent) }),
					form: {
						make_control({ parent, df }) {
							const input = $(df.fieldtype === "Select" ? "<select>" : "<input>").attr("data-fieldname", df.fieldname).appendTo(parent);
							for (const value of (df.options || "").split("\n")) {
								if (df.fieldtype === "Select") $("<option>").val(value).text(value).appendTo(input);
							}
							input.on("change", () => df.onchange());
							return {
								get_value: () => input.val(),
								set_value: async (value) => {
									input.val(value);
									df.onchange();
								},
							};
						},
					},
				},
				async call({ method, args }) {
					calls.push({ method: method.split(".").pop(), args });
					return { message: method.endsWith("get_top_risk_machines") ? result : "MRS-00003" };
				},
				prompt(fields, callback, title, label) {
					prompts.push({ fields, title, label });
					window.submitPrompt = (values) => callback(values);
				},
				confirm(message, callback) {
					prompts.push({ message });
					window.submitPrompt = () => callback();
				},
				show_alert() {},
				set_route(...route) {
					routes.push({ route, options: frappe.route_options });
				},
			};
			window.__ = (text, values = []) => text.replace(/\{(\d+)\}/g, (_, i) => values[i]);
		},
		{ result: RESULT, canSettle }
	);
	await page.addScriptTag({ path: path.join(root, "engineering/engineering/page/top_risk_machines/top_risk_machines.js") });
	await page.evaluate(() => frappe.pages["top-risk-machines"].on_page_load(document.getElementById("wrapper")));
	const flush = () => page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 0)));
	await flush();
	return { browser, page, errors, flush };
}

async function pickSite(page, flush) {
	// Set the value the way a Link control does, so no native change is left pending.
	await page.evaluate(() => $('[data-fieldname="trm_site"]').val("Test Site").trigger("change"));
	await flush();
	await flush();
}

test("asks for a site, then loads and ranks the machines", async () => {
	const { browser, page, errors, flush } = await openPage();
	try {
		assert.equal(await page.textContent(".pm-status"), "Select a site.");
		assert.equal(await page.evaluate(() => calls.length), 0);
		await pickSite(page, flush);
		const call = await page.evaluate(() => calls.at(-1));
		assert.deepEqual(call, {
			method: "get_top_risk_machines",
			args: { site: "Test Site", from_date: "2026-11-11", to_date: "2026-12-11", iot_faults: "Medium and up", show_top: "10" },
		});
		assert.equal(await page.isHidden(".pm-results"), false);
		const ranking = await page.$$eval(".trm-ranking tbody tr", (rows) => rows.map((row) => row.dataset.asset));
		assert.deepEqual(ranking, ["TEST-ADT-01", "TEST-DOZ-01"]);
		assert.equal(await page.getAttribute(".trm-ranking tbody tr:first-child", "class"), "pm-first");
		const first = await page.textContent(".trm-ranking tbody tr:first-child td:nth-child(2) strong");
		assert.equal(first, "Test <ADT> 1");
		const headers = await page.$$eval(".trm-ranking th", (cells) => cells.map((cell) => cell.textContent));
		assert.deepEqual(headers.slice(2, 5), ["1. High IoT C / H", "2. Paper", "3. Other IoT"]);
		const steps = await page.$$eval(".trm-ranking tbody tr:first-child td", (cells) => cells.slice(2, 5).map((cell) => cell.innerText));
		assert.deepEqual(steps, ["2 / 1", "1\n2 medium", "3"]);
		assert.deepEqual(
			await page.$$eval(".re-kpi strong", (cells) => cells.map((cell) => cell.textContent)),
			["2", "3", "3", "1"]
		);
		const dozer = await page.textContent(".trm-ranking tbody tr:nth-child(2)");
		assert.match(dozer, /No IoT data/);
		assert.match(dozer, /New since settled · from 02-12-2026/);
		assert.equal(await page.textContent(".trm-settled-count"), "2");
		assert.equal(await page.locator("[style]").count(), 0, "no inline styles");
		if (process.env.SCREENSHOT) await page.screenshot({ path: process.env.SCREENSHOT, fullPage: true });
		assert.deepEqual(errors, []);
	} finally {
		await browser.close();
	}
});

test("a row opens the Machine Report for that machine and period", async () => {
	const { browser, page, flush } = await openPage();
	try {
		await pickSite(page, flush);
		await page.click(".trm-ranking tbody tr:nth-child(2) td:nth-child(2)");
		const route = await page.evaluate(() => routes.at(-1));
		assert.deepEqual(route.route, ["query-report", "Machine Report"]);
		assert.deepEqual(route.options, { asset: "TEST-DOZ-01", from_date: "2026-11-11", to_date: "2026-12-11", iot_faults: "Medium and up" });
	} finally {
		await browser.close();
	}
});

test("settle asks for a note, saves it and reloads, without opening the report", async () => {
	const { browser, page, flush } = await openPage();
	try {
		await pickSite(page, flush);
		await page.click('[data-settle="TEST-ADT-01"]');
		assert.equal(await page.evaluate(() => routes.length), 0);
		const prompt = await page.evaluate(() => prompts.at(-1));
		assert.equal(prompt.title, "Settle Test &lt;ADT&gt; 1");
		assert.equal(prompt.fields[0].reqd, 1);
		await page.evaluate(() => submitPrompt({ note: "Cooling fan replaced" }));
		await flush();
		const methods = await page.evaluate(() => calls.map((call) => call.method));
		assert.deepEqual(methods.slice(-2), ["settle_machine", "get_top_risk_machines"]);
		assert.deepEqual(await page.evaluate(() => calls.at(-2).args), { asset: "TEST-ADT-01", note: "Cooling fan replaced" });
	} finally {
		await browser.close();
	}
});

test("put back confirms, then reopens the settlement", async () => {
	const { browser, page, flush } = await openPage();
	try {
		await pickSite(page, flush);
		await page.click(".trm-settled-panel summary");
		await page.click('[data-put-back="MRS-00002"]');
		await page.evaluate(() => submitPrompt());
		await flush();
		const methods = await page.evaluate(() => calls.map((call) => call.method));
		assert.deepEqual(methods.slice(-2), ["put_back_machine", "get_top_risk_machines"]);
		assert.deepEqual(await page.evaluate(() => calls.at(-2).args), { settlement: "MRS-00002" });
	} finally {
		await browser.close();
	}
});

test("no Settle or Put back buttons without permission", async () => {
	const { browser, page, flush } = await openPage({ canSettle: false });
	try {
		await pickSite(page, flush);
		assert.equal(await page.locator("[data-settle], [data-put-back]").count(), 0);
	} finally {
		await browser.close();
	}
});
