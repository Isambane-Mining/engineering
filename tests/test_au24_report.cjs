const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const filename = path.join(__dirname, '../engineering/engineering/report/availability_and_utilisation_engine_(24)/availability_and_utilisation_engine_(24).js');

function load() {
    const state = { calls: [], dialogs: [], styles: [] };
    const context = {
        window: { addEventListener() {} },
        __: (text, args = []) => text.replace(/\{(\d+)\}/g, (_, i) => args[i]),
        frappe: {
            query_reports: {},
            datetime: { get_today: () => '2026-03-31', month_start: () => '2026-03-01' },
            utils: { escape_html: value => String(value).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;') },
            db: { get_link_options: () => [] },
            dom: { set_style: css => state.styles.push(css) },
            xcall: async (method, args) => { state.calls.push({ method, args }); return state.rows || []; },
            ui: { Dialog: class {
                constructor(options) { this.options = options; state.dialogs.push(this); this.fields_dict = { configuration: { $wrapper: { html: html => { this.html = html; } } } }; }
                show() { this.shown = true; }
            } },
        },
    };
    vm.createContext(context);
    vm.runInContext(fs.readFileSync(filename, 'utf8'), context);
    return { state, settings: context.frappe.query_reports['Availability and Utilisation Engine (24)'] };
}

test('current filters, Industry and all-assets defaults, explicit Run Report, no summaries', () => {
    const { settings, state } = load();
    assert.deepEqual(Array.from(settings.filters, f => f.label), ['From Date', 'To Date', 'Site', 'Asset', 'Exclude Machines', 'Company', 'Asset Ownership', 'Machine Filter', 'Formula', 'Isambane Calculation Basis']);
    const excluded = settings.filters.find(f => f.fieldname === 'exclude_assets');
    assert.equal(excluded.fieldtype, 'MultiSelectList');
    assert.equal(excluded.options, 'Asset');
    assert.equal(excluded.default, undefined);
    assert.equal(settings.filters.find(f => f.fieldname === 'formula').default, 'Industry Formula');
    assert.equal(settings.filters.find(f => f.fieldname === 'asset_ownership').default, 'All Assets');
    assert.equal(settings.filters.find(f => f.fieldname === 'machine_scope').default, 'All Machines');
    const buttons = [];
    let runs = 0;
    const report = { get_filter_value: () => 'Isambane Formula', get_filter: () => null, page: { page_form: { find: () => ({ length: 0 }) }, main: { addClass() {} }, set_primary_action: (label, fn) => buttons.push({ label, fn }), add_inner_button: (label, fn) => buttons.push({ label, fn }) }, refresh: () => runs++ };
    settings.onload(report);
    assert.equal(buttons[0].label, 'Run Report');
    buttons[0].fn();
    assert.equal(runs, 1);
    assert.equal(buttons[1].label, 'View Startup & Fatigue Configuration');
    assert.equal(state.calls.length, 1);
    assert.ok(state.calls[0].method.endsWith('.get_formula_targets'));
    assert.equal(settings.report_summary, undefined);
    assert.equal(state.dialogs.length, 0);
    assert.equal(state.styles.length, 0, 'presentation uses the existing stylesheet');
});

test('a prepared report keeps Frappe\'s Generate New Report button', () => {
    const { settings } = load();
    const primary = [];
    const report = { prepared_report: true, get_filter_value: () => 'Isambane Formula', get_filter: () => null, page: { page_form: { find: () => ({ length: 0 }) }, main: { addClass() {} }, set_primary_action: label => primary.push(label), add_inner_button() {} } };
    settings.onload(report);
    settings.after_refresh(report);
    assert.deepEqual(primary, []);
});

test('configuration only in dialog, selected sites passed, all four types and escaping', async () => {
    const { settings, state } = load();
    const buttons = [];
    state.rows = ['Weekday', 'Saturday', 'Sunday', 'Holiday'].map(day_type => ({ site: '<script>', day_type, planned_work_hours: 7, industry_calculation_hours: 9 }));
    const report = { get_filter_value: () => ['Uitgevallen'], get_filter: () => null, page: { page_form: { find: () => ({ length: 0 }) }, main: { addClass() {} }, set_primary_action() {}, add_inner_button: (label, fn) => buttons.push(fn) } };
    settings.onload(report);
    await buttons[0]();
    assert.deepEqual(Array.from(state.calls[1].args.sites), ['Uitgevallen']);
    const dialog = state.dialogs[0];
    assert.equal(dialog.shown, true);
    for (const day of ['Weekday', 'Saturday', 'Sunday', 'Holiday']) assert.ok(dialog.html.includes(day));
    assert.ok(dialog.html.includes('Read-only site specifications'));
    assert.ok(dialog.html.includes('Planned Work Hours'));
    assert.ok(dialog.html.includes('Industry Calculation Hours'));
    assert.ok(dialog.html.includes('<td>7</td>'));
    assert.ok(dialog.html.includes('<td>9</td>'));
    assert.ok(dialog.html.includes('&lt;script&gt;'));
    assert.ok(!dialog.html.includes('<script>'));
    report.get_filter_value = () => [];
    await buttons[0]();
    assert.equal(state.calls[2].args.sites.length, 0);
});

test('percent column tints, dashes and bottom total formatting', () => {
    const { settings } = load();
    const format = (value, col) => settings.formatter(value, null, { fieldname: col }, {}, v => String(v));
    assert.ok(format(.875, 'availability_percent').includes('au24-availability'));
    assert.ok(format(.75, 'utilisation_percent').includes('au24-utilisation'));
    assert.ok(format(null, 'utilisation_percent').includes('—'));
    assert.ok(!format(null, 'utilisation_percent').includes('au24-utilisation'));
    assert.ok(format(0, 'availability_percent').includes('0'));
    assert.ok(format(.875, 'availability_percent').includes('87.5'));
    assert.ok(format(.75, 'utilisation_percent').includes('75'));
    const total = settings.formatter('Total / Average', null, { fieldname: 'asset' }, { is_total_row: true }, v => v);
    assert.ok(total.includes('<strong class='));
});

test('one rank column and bottom totals cannot be moved by local sorting/filtering', () => {
    const { settings } = load();
    const options = settings.get_datatable_options({ columns: [{ id: 'index' }, { id: 'asset' }] });
    assert.equal(options.serialNoColumn, false);
    assert.equal(options.inlineFilters, true);
    assert.equal(typeof options.filterRows, 'function');
    assert.ok(options.columns.every(c => c.sortable === false && c.dropdown === false));
});


test('working-hours anomalies warn only on individual shift rows', () => {
    const { settings } = load();
    for (const indent of [0, 1, 2, 3]) {
        const data = { formula: 'Industry Formula', indent, is_atomic: indent === 3, working_hours: 33163,
            effective_working_hours: 12, working_hours_anomaly: true,
            use_of_availability_inconsistent: true, utilisation_inconsistent: true };
        for (const fieldname of ['working_hours', 'use_of_availability_percent', 'utilisation_percent']) {
            const html = settings.formatter(fieldname === 'working_hours' ? 33163 : 1,
                null, { fieldname }, data, String);
            assert.equal(html.includes('⚠'), indent === 3);
            assert.equal(html.includes('Recorded Working Hours: 33163 h'), indent === 3);
            assert.equal(html.includes('Calculation Working Hours: 12 h'), indent === 3);
        }
        const availability = settings.formatter(.75, null, { fieldname: 'availability_percent' }, data, String);
        assert.ok(!availability.includes('⚠'));
    }
});

test('normal and Isambane cells retain their values without anomaly warnings', () => {
    const { settings } = load();
    for (const formula of ['Industry Formula', 'Isambane Formula']) {
        const data = { formula, working_hours: 9, effective_working_hours: 9 };
        const raw = settings.formatter(9, null, { fieldname: 'working_hours' }, data, String);
        assert.equal(raw, '9');
        const percent = settings.formatter(.75, null, { fieldname: 'utilisation_percent' }, data, String);
        assert.ok(percent.includes('75'));
        assert.ok(!percent.includes('⚠'));
    }
});

test('idle spare utilisation shows exclusion tooltip without hiding availability', () => {
    const { settings } = load();
    const data = { formula: 'Industry Formula', is_atomic: true, utilisation_excluded: true };
    const format = (value, fieldname) => settings.formatter(value, null, {fieldname}, data, String);
    assert.ok(format(null, 'utilisation_percent').includes('Idle spare machine-day'));
    assert.ok(format(0, 'utilisation_available').includes('Idle spare machine-day'));
    assert.ok(!format(.75, 'availability_percent').includes('Idle spare machine-day'));
    const night = { formula: 'Industry Formula', is_atomic: true, use_of_availability_excluded: true };
    const formatNight = (value, fieldname) => settings.formatter(value, null, {fieldname}, night, String);
    const excludedUse = formatNight(null, 'use_of_availability_percent');
    assert.match(excludedUse, /Idle spare shift/);
    assert.match(excludedUse, /—/);
    assert.match(formatNight(0, 'use_of_availability_available'), /Idle spare shift/);
    assert.doesNotMatch(formatNight(1, 'availability_percent'), /Idle spare shift/);
    assert.ok(!format(0, 'use_of_availability_percent').includes('Idle spare machine-day'), 'older prepared values keep their original meaning');
});


test('only the two Industry utilisation columns are hidden, including on refresh', () => {
    const { settings } = load();
    const industry = ['asset', 'availability_percent', 'use_of_availability_available',
        'use_of_availability_percent', 'utilisation_available', 'utilisation_percent']
        .map(fieldname => ({ fieldname }));
    const isambane = industry.filter(column => !column.fieldname.startsWith('use_of_availability'));
    const report = {
        columns: industry,
        get_filter_value: () => 'Industry Formula',
        get_filter: () => null,
        page: {
            page_form: { find: () => ({ length: 0 }) },
            main: { addClass() {} },
            set_primary_action() {},
            add_inner_button() {},
        },
        render_datatable() { return this.columns.map(column => column.fieldname); },
    };
    settings.onload(report);
    const expected = ['asset', 'availability_percent', 'use_of_availability_available', 'use_of_availability_percent'];
    assert.deepEqual(report.render_datatable(), expected);
    assert.equal(report.columns, industry, 'print/export retain the original column list');
    assert.deepEqual(report.render_datatable(), expected);
    report.columns = isambane;
    assert.deepEqual(report.render_datatable(), isambane.map(column => column.fieldname));
    assert.equal(report.columns, isambane);
});

test('breakdown text displays safely with a hover title and leaves empty summaries blank', () => {
    const { settings } = load();
    for (const fieldname of ['breakdown_reason', 'breakdown_classification']) {
        const value = '<strong>Hydraulic "line"</strong>';
        const column = { fieldname };
        const html = settings.formatter(value, null, column, { indent: 2 }, String);
        assert.match(html, /title="&lt;strong&gt;Hydraulic &quot;line&quot;&lt;\/strong&gt;"/);
        assert.ok(!html.includes('<strong>Hydraulic'));
        assert.equal(settings.formatter(undefined, null, column, { indent: 0, is_total_row: true }, String), '');
    }
});

test('machine labels distinguish Production blue and Swing/Spare purple without colouring metrics', () => {
    const { settings } = load();
    const render = (field, indent, spare) => settings.formatter('EX01', 0,
        { fieldname: field }, { indent, is_spare_swing_unit: spare }, String);
    assert.match(render('asset', 2, true), /#e6d6ff/);
    assert.match(render('asset', 2, true), /Swing\/Spare/);
    assert.match(render('asset', 2, false), /#dbeafe/);
    assert.match(render('asset', 2, false), /Production/);
    assert.doesNotMatch(render('asset', 2, undefined), /au24-machine-scope/);
    assert.doesNotMatch(render('asset', 3, true), /au24-machine-scope/);
    assert.doesNotMatch(render('working_hours', 2, true), /au24-machine-scope/);
});
