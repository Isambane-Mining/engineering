// Bench-free test for the Machine Map report script: node --test tests/test_machine_map.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

// A stand-in Leaflet that records what was drawn.
function fakeLeaflet(drawn) {
	const shape = (kind, at) => {
		const item = { kind, at, popup: null, tooltip: null };
		item.addTo = (layer) => (layer.items ? layer.items.push(item) : null, item);
		item.bindPopup = (html) => ((item.popup = html), item);
		item.bindTooltip = (html, options) => ((item.tooltip = { html, options }), item);
		return item;
	};
	return {
		map: () => {
			const map = { fitted: null };
			map.setView = () => map;
			map.fitBounds = (bounds, options) => (map.fitted = { bounds, options });
			drawn.map = map;
			return map;
		},
		tileLayer: () => ({ addTo: () => {} }),
		featureGroup: () => {
			const layer = { items: [] };
			layer.addTo = () => layer;
			layer.clearLayers = () => (layer.items = []);
			layer.getLayers = () => layer.items;
			layer.getBounds = () => "bounds";
			drawn.layer = layer;
			return layer;
		},
		polyline: (points) => shape("line", points),
		circleMarker: (at) => shape("point", at),
		latLngBounds: (points) => ({ points }),
	};
}

function loadReport({ siteView = [], sites = [] } = {}) {
	const drawn = {};
	const required = [];
	const calls = [];
	const frappe = {
		query_reports: {},
		call: async (options) => {
			calls.push({ method: options.method.split(".").pop(), args: options.args });
			return { message: options.method.endsWith(".located_sites") ? sites : siteView };
		},
		require: async (items) => required.push(...items),
		datetime: {
			get_today: () => "2026-12-14",
			add_days: (day, days) => (day === "2026-12-14" && days === -7 ? "2026-12-07" : "?"),
			str_to_user: (value) => `user:${value}`,
		},
		utils: {
			escape_html: (text) =>
				String(text)
					.replace(/&/g, "&amp;")
					.replace(/</g, "&lt;")
					.replace(/>/g, "&gt;")
					.replace(/"/g, "&quot;"),
			map_defaults: { center: [0, 0], tiles: { default_tile: { url: "tiles", options: {} } } },
		},
	};
	const $ = (html) => ({ insertBefore: () => [{ html }] });
	const source = fs.readFileSync("engineering/engineering/report/machine_map/machine_map.js", "utf8");
	vm.runInNewContext(source, { frappe, __: (text) => text, $, L: fakeLeaflet(drawn) });
	return { definition: frappe.query_reports["Machine Map"], drawn, required, calls, frappe };
}

// Arrays made inside the vm have another Array prototype; compare plain copies.
const plain = (value) => JSON.parse(JSON.stringify(value));

const reportWith = (data) => ({ data, $report: {}, get_filter_value: () => "Test Site" });

const ROWS = [
	{ asset: "TEST-01", time: "2026-12-06 08:00:00", latitude: -26.1, longitude: 28.9 },
	{ asset: "TEST-01", time: "2026-12-06 14:00:00", latitude: -26.2, longitude: 28.8 },
	{ asset: "<b>TEST-02</b>", time: "2026-12-06 14:00:00", latitude: -26.3, longitude: 28.7 },
];

test("filters: site required, last seven days by default", () => {
	const { definition } = loadReport();
	const by_name = Object.fromEntries(definition.filters.map((f) => [f.fieldname, f]));
	assert.equal(by_name.site.reqd, 1);
	assert.equal(by_name.from_date.default, "2026-12-07");
	assert.equal(by_name.to_date.default, "2026-12-14");
});

test("draws one line per machine and labels its last point, escaped", async () => {
	const { definition, drawn, required } = loadReport();
	await definition.after_refresh(reportWith(ROWS));
	assert.deepEqual(plain(required), ["leaflet.bundle.js", "leaflet.bundle.css"]);
	const lines = drawn.layer.items.filter((item) => item.kind === "line");
	assert.deepEqual(plain(lines.map((line) => line.at)), [
		[
			[-26.1, 28.9],
			[-26.2, 28.8],
		],
		[[-26.3, 28.7]],
	]);
	const labels = drawn.layer.items.filter((item) => item.tooltip).map((item) => [item.at, item.tooltip.html]);
	assert.deepEqual(plain(labels), [
		[[-26.2, 28.8], "TEST-01"],
		[[-26.3, 28.7], "&lt;b&gt;TEST-02&lt;/b&gt;"],
	]);
	const popups = drawn.layer.items.filter((item) => item.popup).map((item) => item.popup);
	assert.equal(popups[0], "TEST-01<br>user:2026-12-06 08:00:00");
	assert.equal(drawn.map.fitted.bounds, "bounds");
	assert.equal(drawn.map.fitted.options.maxZoom, 15);
});

test("a refresh redraws on the same map, and no data leaves it empty", async () => {
	const { definition, drawn } = loadReport();
	const report = reportWith(ROWS);
	await definition.after_refresh(report);
	const map = drawn.map;
	report.data = [];
	await definition.after_refresh(report);
	assert.equal(drawn.map, map);
	assert.equal(drawn.layer.items.length, 0);
});

test("no points in the range: opens over the site's last known positions", async () => {
	const { definition, drawn, calls } = loadReport({ siteView: [[-26.1, 28.9]] });
	await definition.after_refresh(reportWith([]));
	assert.deepEqual(plain(calls), [{ method: "site_view", args: { site: "Test Site" } }]);
	assert.deepEqual(plain(drawn.map.fitted.bounds), { points: [[-26.1, 28.9]] });
});

test("no points and no site position: the map stays where it was", async () => {
	const { definition, drawn } = loadReport({ siteView: [] });
	await definition.after_refresh(reportWith([]));
	assert.equal(drawn.map.fitted, null);
});

test("the Site filter offers only the sites the server can locate", async () => {
	const { definition, calls } = loadReport({ sites: ["Test Site"] });
	const site = definition.filters.find((f) => f.fieldname === "site");
	await definition.onload();
	assert.deepEqual(plain(calls), [{ method: "located_sites" }]);
	assert.deepEqual(plain(site.get_query()), { filters: { name: ["in", ["Test Site"]] } });
});

test("the Machine filter searches only the site's machines with a position", () => {
	const { definition, frappe } = loadReport();
	frappe.query_report = { get_filter_value: (name) => (name === "site" ? "Test Site" : null) };
	const machine = definition.filters.find((f) => f.fieldname === "asset");
	assert.deepEqual(plain(machine.get_query()), {
		query: "engineering.engineering.report.machine_map.machine_map.machine_query",
		filters: { site: "Test Site" },
	});
});

test("rows newest first still draw each route oldest to newest", async () => {
	const { definition, drawn } = loadReport();
	await definition.after_refresh(reportWith([...ROWS].reverse()));
	const lines = drawn.layer.items.filter((item) => item.kind === "line");
	assert.deepEqual(plain(lines.find((line) => line.at.length === 2).at), [
		[-26.1, 28.9],
		[-26.2, 28.8],
	]);
	const label = drawn.layer.items.find((item) => item.tooltip && item.tooltip.html === "TEST-01");
	assert.deepEqual(plain(label.at), [-26.2, 28.8]);
});
