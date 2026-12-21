const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const file = path.join(__dirname, '../engineering/engineering/report/down_time/down_time.js');
const source = fs.readFileSync(file, 'utf8');

function load() {
    const calls = [];
    const state = { report_date: '2026-12-21', site: 'Uitgevallen' };
    const reportWrapper = { visible: false, toggle(visible) { this.visible = visible; } };
    const report = { data: [], $report: reportWrapper, get_filter_value: key => state[key] };
    const callbacks = [];
    const ctx = {
        __: text => text,
        $: () => ({ remove() {} }),
        frappe: {
            query_reports: {},
            query_report: report,
            datetime: { get_today: () => state.report_date },
            call: args => callbacks.push(args.callback),
        },
        render_downtime_cards: r => calls.push(['cards', r]),
        render_previous_day_avail_util_summary: data => calls.push(['summary', data]),
        hide_generate_button() {},
        add_signoff_button() {},
        setup_mobile_downtime_view() {},
    };
    vm.createContext(ctx);
    const settings = source.slice(0, source.indexOf('function add_signoff_button'));
    const loadSummary = source.slice(source.indexOf('function load_previous_day_avail_util_summary'),
        source.indexOf('function render_previous_day_avail_util_summary'));
    vm.runInContext(settings + '\n' + loadSummary, ctx);
    return { ctx, report, state, callbacks, calls };
}

test('verification cards are refreshed only after the main report data has resolved, even with zero rows', () => {
    const { ctx, report, callbacks, calls } = load();
    const settings = ctx.frappe.query_reports['Down Time'];
    settings.onload(report);
    assert.deepEqual(calls, []);
    assert.equal(callbacks.length, 0);
    settings.after_refresh(report);
    assert.deepEqual(calls, [['cards', report]]);
    assert.equal(callbacks.length, 1);
});

test('late previous-day data never overwrites the cards after a date or site change', () => {
    const { ctx, report, state, callbacks, calls } = load();
    ctx.load_previous_day_avail_util_summary(report);
    state.site = 'Koppie';
    ctx.load_previous_day_avail_util_summary(report);
    const right = { previous_date: '2026-12-20', site: 'Koppie' };
    callbacks[1]({ message: right });
    callbacks[0]({ message: { previous_date: '2026-12-20', site: 'Uitgevallen' } });
    assert.deepEqual(calls, [['summary', right]]);
});


test('keeps Generate New Report available for prepared Down Time results', () => {
    const start = source.indexOf('function hide_generate_button');
    const end = source.indexOf('function is_mobile_downtime_view');
    const ctx = { setTimeout: () => { throw Error('prepared report action must not be hidden'); } };
    vm.createContext(ctx);
    vm.runInContext(source.slice(start, end), ctx);
    ctx.hide_generate_button({ prepared_report: true, page: {
        clear_primary_action: () => { throw Error('prepared report action must not be cleared'); },
    } });
});

test('Sign-Off shows the report wrapper on the first refresh even when Frappe leaves it hidden', () => {
    const { ctx, report } = load();
    const settings = ctx.frappe.query_reports['Down Time'];
    settings.onload(report);
    assert.equal(report.$report.visible, false);
    settings.after_refresh(report);
    assert.equal(report.$report.visible, true);
});

test('a refresh does not uncover Sign-Off while Hourly/Daily Reports is selected', () => {
    const { ctx, report } = load();
    report.__active_downtime_tab = 'saved';
    report.$report.visible = true;
    ctx.frappe.query_reports['Down Time'].after_refresh(report);
    assert.equal(report.$report.visible, false);
});

function loadVerification() {
    const rows = [];
    const submission = [];
    const requests = [];
    const state = { report_date: '2026-05-08', site: 'Uitgevallen', shift: '', asset_category: '' };
    const report = { report_name: 'Down Time', prepared_report: true, data: [], get_filter_value: key => state[key] };
    const chain = { length: 1 };
    for (const method of ['addClass', 'append', 'attr', 'css', 'find', 'first', 'off', 'prop',
        'remove', 'removeClass', 'text', 'toggle', 'toggleClass']) {
        chain[method] = () => chain;
    }
    const ctx = vm.createContext({
        __: s => s,
        $: () => chain,
        frappe: { query_report: report, user_roles: ['Engineering Manager'], session: { user: 'lab@example.test' },
            call: args => requests.push(args) },
        render_downtime_cards: (...args) => rows.push(args),
        setup_downtime_submission_ui: (...args) => submission.push(args),
    });
    const start = source.indexOf('const downtime_summary_cache');
    const end = source.indexOf('// LAB verification interface:', start);
    vm.runInContext(source.slice(start, end), ctx);
    return { ctx, report, state, requests, rows, submission };
}

function verificationResult(all_records, overrides = {}) {
    const count = { total: all_records.length, verified: 0 };
    return { message: { summary: { Engineering: count, Production: count },
        all_records, outstanding_records: all_records, ...overrides } };
}

test('uses authoritative verification rows before enabling sign-off, even when the prepared report has none', () => {
    const { ctx, report, requests, rows, submission } = loadVerification();
    const records = Array.from({ length: 26 }, (_, i) => ({ breakdown_docname: 'BD-' + i }));
    ctx.load_downtime_summary_readonly(report);
    requests[0].callback(verificationResult(records));
    assert.deepEqual(rows, [[report, records, false]]);
    assert.equal(submission.length, 1);
    assert.deepEqual(report.data, []);
});

test('filters verification cards by current asset category without changing the authoritative total', () => {
    const { ctx, report, state, requests, rows, submission } = loadVerification();
    const records = [{ asset_category: 'Excavator' }, { asset_category: 'ADT' }];
    ctx.load_downtime_summary_readonly(report);
    state.asset_category = 'ADT';
    requests[0].callback(verificationResult(records));
    assert.deepEqual(Array.from(rows[0][1]), [records[1]]);
    assert.equal(submission[0][0].summary.Engineering.total, 2);
});

test('late responses and legacy sign-off do not rebuild cards for the wrong scope', () => {
    const { ctx, report, state, requests, rows, submission } = loadVerification();
    ctx.load_downtime_summary_readonly(report);
    state.report_date = '2026-05-09';
    requests[0].callback(verificationResult([{ breakdown_docname: 'previous' }]));
    assert.deepEqual(rows, []);
    ctx.load_downtime_summary_readonly(report);
    requests[1].callback(verificationResult([], { historical_workflow: true }));
    assert.deepEqual(rows, []);
    assert.deepEqual(submission, []);
});
