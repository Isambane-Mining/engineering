// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

(() => {
	// Machine categories offered in the Category and Asset dropdowns.
	const PLANT_CATEGORIES = [
		"ADT",
		"Compressors",
		"Diesel Bowsers",
		"Dozer",
		"Drills",
		"Excavator",
		"FEL",
		"Generator",
		"GHT",
		"Grader",
		"LDV",
		"Lightning Plant",
		"Loader",
		"Mobile Crusher",
		"RDT",
		"Service Truck",
		"TLB",
		"Vehicles",
		"Water Bowser",
		"Water pump",
	];
	// Locations that aren't sites.
	const HIDDEN_LOCATIONS = ["Duplicate Assets", "Sold Assets"];
	// Filters that only narrow the Asset dropdown; they never run the report.
	const NARROWING = { site: "location", asset_category: "asset_category", item_code: "item_code" };
	const PILLS = {
		Critical: "red",
		High: "red",
		Medium: "orange",
		Watch: "orange",
		Low: "yellow",
		"Data issue": "yellow",
		OK: "green",
	};

	const value = (report, fieldname) => report.get_filter_value(fieldname) || "";

	// Only links into the desk that the server built.
	const source_link = (url) => typeof url === "string" && url.startsWith("/app/");

	async function asset_details(asset) {
		const response = await frappe.db.get_value("Asset", asset, Object.values(NARROWING));
		return (response && response.message) || {};
	}

	// Clear the asset when it no longer matches Site, Category or Item Code.
	async function clear_mismatched_asset(report) {
		const asset = value(report, "asset");
		if (!asset) {
			return;
		}
		const details = await asset_details(asset);
		const mismatch = Object.entries(NARROWING).some(
			([fieldname, assetfield]) =>
				value(report, fieldname) && details[assetfield] !== value(report, fieldname)
		);
		if (mismatch) {
			report.set_filter_value("asset", "");
		}
	}

	// Fill empty Site, Category and Item Code from the chosen asset, then run once.
	async function on_asset_change(report) {
		const asset = value(report, "asset");
		if (asset) {
			const details = await asset_details(asset);
			const fill = {};
			for (const [fieldname, assetfield] of Object.entries(NARROWING)) {
				const found = details[assetfield];
				if (found && !value(report, fieldname) && !HIDDEN_LOCATIONS.includes(found)) {
					fill[fieldname] = found;
				}
			}
			if (Object.keys(fill).length) {
				report.set_filter_value(fill);
			}
		}
		report.refresh();
	}

	function asset_filters(report) {
		const filters = { docstatus: 1 };
		filters.asset_category = value(report, "asset_category") || ["in", PLANT_CATEGORIES];
		if (value(report, "site")) {
			filters.location = value(report, "site");
		}
		if (value(report, "item_code")) {
			filters.item_code = value(report, "item_code");
		}
		return filters;
	}

	frappe.query_reports["Machine Report"] = {
		filters: [
			{
				fieldname: "site",
				label: __("Site"),
				fieldtype: "Link",
				options: "Location",
				get_query: () => ({ filters: { name: ["not in", HIDDEN_LOCATIONS] } }),
				on_change: clear_mismatched_asset,
			},
			{
				fieldname: "asset_category",
				label: __("Category"),
				fieldtype: "Link",
				options: "Asset Category",
				get_query: () => ({ filters: { name: ["in", PLANT_CATEGORIES] } }),
				on_change: clear_mismatched_asset,
			},
			{
				fieldname: "item_code",
				label: __("Item Code"),
				fieldtype: "Link",
				options: "Item",
				get_query: () => ({
					filters: {
						is_fixed_asset: 1,
						asset_category:
							value(frappe.query_report, "asset_category") || ["in", PLANT_CATEGORIES],
					},
				}),
				on_change: clear_mismatched_asset,
			},
			{
				fieldname: "asset",
				label: __("Asset"),
				fieldtype: "Link",
				options: "Asset",
				reqd: 1,
				get_query: () => ({ filters: asset_filters(frappe.query_report) }),
				on_change: on_asset_change,
			},
			{
				fieldname: "from_date",
				label: __("From Date"),
				fieldtype: "Date",
				default: frappe.datetime.add_days(frappe.datetime.get_today(), -30),
			},
			{
				fieldname: "to_date",
				label: __("To Date"),
				fieldtype: "Date",
				default: frappe.datetime.get_today(),
			},
			{
				fieldname: "iot_faults",
				label: __("IoT Faults"),
				fieldtype: "Select",
				options: "All\nMedium and up\nHigh and up\nCritical",
				default: "Medium and up",
			},
		],

		formatter(value, row, column, data, default_formatter) {
			const formatted = default_formatter(value, row, column, data);
			if (column.fieldname === "source" && data && source_link(data.source_url)) {
				const href = frappe.utils.escape_html(data.source_url);
				const text = frappe.utils.escape_html(String(data.source || ""));
				return `<a class="btn btn-xs btn-default" href="${href}" target="_blank" rel="noopener" title="${__("Open the records behind this row")}">${text} ↗</a>`;
			}
			if (column.fieldname !== "severity" || !data || !data.severity) {
				return formatted;
			}
			const colour = PILLS[data.severity] || "gray";
			const label = frappe.utils.escape_html(String(data.severity));
			return `<span class="indicator-pill ${colour}">${label}</span>`;
		},
	};
})();
