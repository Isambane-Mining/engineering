// Exercise the actual Desk formatter without a browser or Frappe site.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
let basis = '85% A & U';
const context = {
    __: value => value,
    flt: value => Number(value) || 0,
    frappe: {
        query_reports: {},
        datetime: { month_start: () => '2026-10-01', month_end: () => '2026-10-31' },
        query_report: { get_filter_value: () => basis },
        utils: { escape_html: value => String(value) },
    },
};
context.window = context;
vm.runInNewContext(fs.readFileSync(path.join(__dirname,
    '../engineering/engineering/report/availability_and_utilisation_month_end_report/availability_and_utilisation_month_end_report.js'), 'utf8'), context);
const report = context.frappe.query_reports['Availability and Utilisation Month End Report'];
const ownership = report.filters.find(field => field.fieldname === 'asset_ownership');
assert.equal(ownership.default, 'All Assets');
assert.deepEqual(ownership.options.split('\n').sort(),
    ['All Assets', 'Isambane & Excavo Assets', 'Suppliers Assets'].sort());
const formatter = report.formatter;
for (const field of ['avail_percent', 'util_percent']) {
    for (const value of [null, undefined, '']) {
        const html = formatter(value, 0, { fieldname: field },
            { asset_name: 'EX015', [field]: value }, raw => raw == null ? '' : String(raw));
        assert.match(html, /N\/A/, `${field} must disclose an undefined denominator`);
        assert.doesNotMatch(html, /#fee2e2/, 'N/A must not look like measured zero performance');
    }
    const html = formatter(0, 0, { fieldname: field },
        { asset_name: 'EX015', [field]: 0 }, String);
    assert.doesNotMatch(html, /N\/A/, 'A measured zero must remain zero');
}
console.log('Month End formatter: undefined availability/utilisation are N/A; real zero remains zero.');

const render = (field, value) => formatter(value, 0, { fieldname: field },
    { asset_name: 'TEST001', [field]: value }, raw => raw == null ? '' : String(raw));

basis = 'Industry Formula';
// At 80% use of availability and 66.7% scheduled-hours utilisation, only
// the operational measure should be green (target: 75%).
assert.match(render('use_of_availability_percent', 80), /#dcfce7/);
assert.equal(render('util_percent', 66.7), '66.7');
assert.match(render('use_of_availability_percent', 74.9), /#dbeafe/);
assert.match(render('use_of_availability_percent', 64.9), /#fee2e2/);
assert.match(render('use_of_availability_percent', null), /N\/A/);
assert.match(render('util_percent', null), /N\/A/);
assert.match(render('avail_percent', 85), /#dcfce7/);
basis = '85% A & U';
assert.match(render('util_percent', 80), /#dbeafe/);
basis = '100% A & U';
assert.match(render('util_percent', 80), /#fee2e2/);
console.log('Industry target and N/A apply to Use of Availability; scheduled-hours diagnostic is not scored; legacy unchanged.');

assert.equal(report.filters.find(field => field.fieldname === 'au_target_filter').default,
    'Industry Formula', 'opening Month End directly must default to Industry Formula');
assert.equal(report.filters.find(field => field.fieldname === 'location').reqd, 1,
    'Industry Formula must wait for a Production Site');
assert.equal(report.initial_depth, 0, 'only category totals visible on open');
assert.equal(report.tree, true, 'use Frappe native tree navigation');
assert.deepEqual(report.filters.find(field => field.fieldname === 'asset_category').options.split('\n').slice(0, 4),
    ['All Equipment', 'ADT', 'Excavator', 'Dozer']);

let legend = null;
context.$ = markup => ({
    prependTo() {
        assert.match(markup, /au-target-colour-legend/);
        legend = {
            length: 1,
            html: content => { legend.content = content; },
            text: content => { legend.content = content; },
            remove: () => { legend = null; },
        };
        return legend;
    },
});
context.frappe.query_report.page = { main: { find: () => legend || { length: 0, remove() {} } } };
basis = 'Industry Formula';
context.au_month_end_update_target_legend();
assert.equal(legend, null, 'Industry Formula must not render a target legend');
basis = '85% A & U';
context.au_month_end_update_target_legend();
assert.match(legend.content, /Colour Legend \(85% A & U\)/);
basis = 'Industry Formula';
context.au_month_end_update_target_legend();
assert.equal(legend, null, 'switching to Industry must remove the previous legend');
