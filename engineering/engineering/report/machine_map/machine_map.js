// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

(() => {
	const METHOD = "engineering.engineering.report.machine_map.machine_map";
	// Sites the map can open over (located_sites); others have no position to show.
	let located_sites = [];
	const esc = (value) => frappe.utils.escape_html(String(value == null ? "" : value));

	// The report rows grouped per machine, oldest point first (the grid lists newest first).
	function routes(data) {
		const by_machine = {};
		for (const row of data || []) {
			if (row.latitude == null || row.longitude == null) continue;
			(by_machine[row.asset] = by_machine[row.asset] || []).push(row);
		}
		for (const rows of Object.values(by_machine)) {
			rows.sort((a, b) => (a.time < b.time ? -1 : a.time > b.time ? 1 : 0));
		}
		return by_machine;
	}

	// One line per machine through its points, the machine's name at its last point.
	// Frappe's Leaflet, tiles and map-view-container class, as in its own Map View.
	// With no points in the range, the map opens over the site (see site_view).
	async function draw(report) {
		if (!report.machine_map) {
			const $map = $('<div class="map-view-container"></div>').insertBefore(report.$report);
			const tile = frappe.utils.map_defaults.tiles.default_tile;
			report.machine_map = L.map($map[0]).setView(frappe.utils.map_defaults.center, 13);
			L.tileLayer(tile.url, tile.options).addTo(report.machine_map);
			report.machine_layer = L.featureGroup().addTo(report.machine_map);
		}
		const layer = report.machine_layer;
		layer.clearLayers();
		for (const [asset, rows] of Object.entries(routes(report.data))) {
			const points = rows.map((row) => [row.latitude, row.longitude]);
			L.polyline(points).addTo(layer);
			rows.forEach((row, i) => {
				const marker = L.circleMarker(points[i]).addTo(layer);
				marker.bindPopup(`${esc(asset)}<br>${esc(frappe.datetime.str_to_user(row.time))}`);
			});
			L.circleMarker(points[points.length - 1])
				.bindTooltip(esc(asset), { permanent: true })
				.addTo(layer);
		}
		if (layer.getLayers().length) {
			report.machine_map.fitBounds(layer.getBounds(), { maxZoom: 15 });
			return;
		}
		const site = report.get_filter_value("site");
		if (!site) return;
		const { message: points } = await frappe.call({ method: `${METHOD}.site_view`, args: { site } });
		if (points && points.length) {
			report.machine_map.fitBounds(L.latLngBounds(points), { maxZoom: 15 });
		}
	}

	frappe.query_reports["Machine Map"] = {
		filters: [
			{
				fieldname: "site",
				label: __("Site"),
				fieldtype: "Link",
				options: "Location",
				reqd: 1,
				get_query: () => ({ filters: { name: ["in", located_sites] } }),
			},
			{
				fieldname: "asset",
				label: __("Machine"),
				fieldtype: "Link",
				options: "Asset",
				// Only the site's machines with a Bell position (machine_query).
				get_query: () => ({
					query: `${METHOD}.machine_query`,
					filters: { site: frappe.query_report.get_filter_value("site") },
				}),
			},
			{
				fieldname: "from_date",
				label: __("From Date"),
				fieldtype: "Date",
				default: frappe.datetime.add_days(frappe.datetime.get_today(), -7),
			},
			{
				fieldname: "to_date",
				label: __("To Date"),
				fieldtype: "Date",
				default: frappe.datetime.get_today(),
			},
		],

		async onload() {
			const { message } = await frappe.call({ method: `${METHOD}.located_sites` });
			located_sites = message || [];
		},

		async after_refresh(report) {
			await frappe.require(["leaflet.bundle.js", "leaflet.bundle.css"]);
			await draw(report);
		},
	};
})();
