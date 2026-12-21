const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const file = process.argv[2] || path.join(__dirname, "..", "engineering", "engineering", "page",
    "daily_availability_and_utilization_dashboard", "daily_availability_and_utilization_dashboard.js");

function dashboard(storage) {
    const calls = [];
    const fields = {};
    let opened;
    const Page = vm.runInNewContext(fs.readFileSync(file, "utf8") + "\nDailyAvailabilityAndUtilizationDashboardPage", {
        __: (value) => value,
        frappe: {
            pages: {"daily-availability-and-utilization-dashboard": {}},
            session: {user: "test@example.invalid"},
        },
        localStorage: storage,
        $: Object.assign(() => ({}), {param: (values) => new URLSearchParams(values).toString()}),
        window: {open: (value) => { opened = value; }},
    });
    Page.prototype.make = () => {};
    const page = new Page({}, {});
    page.last_site_storage_key = "last-site";
    page.pdf_method = "download_dashboard_pdf";
    page.page = {add_field: (definition) => {
        fields[definition.fieldname] = definition;
        let value = definition.default;
        return {set_value: async (next) => { value = next; }, get_value: () => value, $wrapper: {hide() {}}};
    }};
    page.body = {find: () => ({html() {}})};
    page.load_dashboard = () => calls.push(page.get_values());
    page.set_production_dates_from_site = async () => {
        await page.start_date.set_value("2026-12-14");
        await page.end_date.set_value("2026-12-18");
    };
    page.make_filters();
    return {page, fields, calls, opened: () => new URL(opened, "https://example.invalid").searchParams};
}

test("first render defaults to Industry Formula and All Assets while restoring only a saved site", async () => {
    const {page, fields, calls} = dashboard({getItem(key) {
        assert.equal(key, "last-site");
        return "Klipfontein";
    }});
    assert.equal(page.active_dashboard_tab, "au");
    assert.equal(fields.au_target_filter.default, "Industry Formula");
    assert.equal(fields.asset_ownership.default, "All Assets");
    await page.set_defaults();
    assert.equal(calls.length, 1);
    assert.equal(calls[0].location, "Klipfontein");
    assert.equal(calls[0].au_target_filter, "Industry Formula");
    assert.equal(calls[0].asset_ownership, "All Assets");
});

test("disabled browser storage does not affect default controls", async () => {
    const {page, calls} = dashboard({getItem() { throw new Error("disabled"); }});
    await page.set_defaults();
    assert.equal(page.get_values().au_target_filter, "Industry Formula");
    assert.equal(page.get_values().asset_ownership, "All Assets");
    assert.equal(calls.length, 0);
});

test("blank controls use dashboard defaults for PDF; actual overrides stay available", async () => {
    const {page, opened} = dashboard({getItem: () => "Klipfontein"});
    await page.set_defaults();
    await page.au_target_filter.set_value("");
    await page.asset_ownership.set_value("");
    page.download_pdf();
    assert.equal(opened().get("au_target_filter"), "Industry Formula");
    assert.equal(opened().get("asset_ownership"), "All Assets");
    assert.equal(opened().get("dashboard_tab"), "au");
    page.active_dashboard_tab = "hours";
    await page.au_target_filter.set_value("85% A & U");
    await page.asset_ownership.set_value("Suppliers Assets");
    assert.equal(page.get_values().au_target_filter, "85% A & U");
    assert.equal(page.get_values().asset_ownership, "Suppliers Assets");
    page.download_pdf();
    assert.equal(opened().get("au_target_filter"), "85% A & U");
    assert.equal(opened().get("asset_ownership"), "Suppliers Assets");
    assert.equal(opened().get("dashboard_tab"), "hours");
});
