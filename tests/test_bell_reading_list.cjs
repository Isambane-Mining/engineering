/* Browser regression for the list toggle; optional read-only LAB row snapshot. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('../../raven/node_modules/playwright');
const doctype = 'Bell Operating Hours Reading';
const source = path.resolve(__dirname,
    '../engineering/engineering/doctype/bell_operating_hours_reading/bell_operating_hours_reading_list.js');

(async () => {
    const browser = await chromium.launch({ headless: true });
    try {
        const page = await browser.newPage();
        await page.setContent('<main id="toolbar"></main>');
        await page.evaluate(() => {
            window.__ = text => text;
            window.frappe = { listview_settings: {}, call: async () => ({message: (window.rows || [])
                .filter(row => !row.duplicate_of && !row.superseded_by && row.import_status !== 'Resolved')
                .map(row => row.name)}) };
            window.controls = [];
            window.listview = {
                doctype: 'Bell Operating Hours Reading', start: 100, refreshes: 0,
                filters: [],
                get_filters_for_args() {
                    const controls = Object.entries(this.page.fields_dict)
                        .filter(([, field]) => field.get_value())
                        .map(([name, field]) => [this.doctype, name, '=', field.get_value()]);
                    return this.filters.map(f => f.slice()).concat(controls);
                },
                refresh() { this.refreshes++; },
                page: { fields_dict: {}, add_field(df) {
                    const label = document.createElement('label');
                    const input = document.createElement('input');
                    input.type = 'checkbox';
                    input.checked = Boolean(df.default);
                    label.append(input, df.label);
                    document.querySelector('#toolbar').append(label);
                    const control = { get_value: () => Number(input.checked) };
                    this.fields_dict[df.fieldname] = control;
                    input.addEventListener('change', () => df.change());
                    window.controls.push(control);
                    return control;
                } }
            };
        });
        await page.addScriptTag({ path: source });
        assert.equal(await page.evaluate(() => typeof frappe.listview_settings[
            'Bell Operating Hours Reading'].onload), 'function', 'list must install its toggle');
        await page.evaluate(() => frappe.listview_settings['Bell Operating Hours Reading'].onload(listview));
        const toggle = page.getByRole('checkbox', { name: 'Show Historical Duplicates' });
        assert.equal(await toggle.isVisible(), true);
        assert.equal(await toggle.isChecked(), false);
        const rows = process.env.BELL_LIST_ROWS
            ? JSON.parse(fs.readFileSync(process.env.BELL_LIST_ROWS, 'utf8'))
            : [{ name: 'canonical', import_status: 'Success', duplicate_of: null }, { name: 'outstanding', import_status: 'No Hours' }, { name: 'historical', import_status: 'Success', duplicate_of: 'canonical' }, { name: 'resolved attempt', import_status: 'Resolved', resolved_by: 'canonical' }];
        const original = JSON.stringify(rows);
        await page.evaluate(rows => { window.rows = rows; }, rows);
        await page.evaluate(() => listview.refresh());
        const visible = () => page.evaluate(() => {
            const filters = listview.get_filters_for_args();
            return rows.filter(row => filters.every(f => {
                if (f[1] === 'duplicate_of' && f[2] === 'is' && f[3] === 'not set') {
                    return !row.duplicate_of;
                }
                if (f[1] === 'import_status' && f[2] === '!=' && f[3] === 'Resolved') {
                    return row.import_status !== 'Resolved';
                }
                if (f[1] === 'name' && f[2] === 'in') return f[3].includes(row.name);
                return true;
            })).map(row => row.name);
        });
        const canonical = rows.filter(row => !row.duplicate_of && row.import_status !== 'Resolved').map(row => row.name);
        assert.deepEqual(await visible(), canonical);
        await toggle.check();
        assert.deepEqual(await visible(), rows.filter(row => row.import_status !== 'Resolved').map(row => row.name));
        assert.equal(await page.evaluate(() => listview.start), 0, 'toggle resets pagination');
        await toggle.uncheck();
        assert.deepEqual(await visible(), canonical);
        assert.equal(await page.evaluate(() => listview.refreshes), 3);
        await page.evaluate(() => {
            listview.filters = [['Bell Operating Hours Reading', 'asset', '=', 'IS0601']];
        });
        assert.equal(await page.evaluate(() => listview.get_filters_for_args()[0][1]), 'asset');
        await toggle.check();
        assert.equal(await page.evaluate(() => listview.get_filters_for_args().length), 2);
        await toggle.uncheck();
        await page.evaluate(() => { listview.filters = []; });
        assert.deepEqual(await visible(), canonical, 'clearing saved filters keeps duplicates hidden');
        assert.equal(JSON.stringify(await page.evaluate(() => rows)), original, 'audit records unchanged');
        const history = page.getByRole('checkbox', { name: 'Show Resolved Attempts' });
        assert.equal(await history.isChecked(), false);
        await history.check();
        assert.deepEqual(await visible(), rows.filter(row => !row.duplicate_of).map(row => row.name));
        await toggle.check();
        assert.deepEqual(await visible(), rows.map(row => row.name));
        assert.equal(await page.evaluate(() => listview.get_filters_for_args().length), 0);
        await history.uncheck();
        await toggle.uncheck();
        assert.deepEqual(await visible(), canonical);
        const badges = await page.evaluate(() => {
            const settings = frappe.listview_settings['Bell Operating Hours Reading'];
            return ['Success', 'Failed', 'No Hours', 'Resolved'].map(import_status => settings.get_indicator({ import_status })[0]);
        });
        assert.deepEqual(badges, ['Success', 'Failed', 'No Hours', 'Resolved']);
        console.log(`PASS: default ${canonical.length}, enabled ${rows.length}, disabled ${canonical.length}; pagination, filters, badges and audit links preserved.`);
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
