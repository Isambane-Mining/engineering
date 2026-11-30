/* Browser-only rendering/navigation checks. No site login, API calls or writes. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('../../raven/node_modules/playwright');
const root = path.resolve(__dirname, '..');
const pageDir = path.join(root, 'engineering/engineering/page/machine_iot_api');
(async () => {
    const browser = await chromium.launch({ headless: true });
    try {
        const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
        const errors = [];
        page.on('pageerror', error => errors.push(error.message));
        await page.setContent('<html><body><main id="wrapper"></main></body></html>');
        await page.addScriptTag({ path: path.resolve(root, '../frappe/node_modules/jquery/dist/jquery.js') });
        await page.addStyleTag({ path: path.join(root, 'engineering/public/css/engineering.css') });
        await page.evaluate(() => {
            const labels = [['fleet', 'Machine & Fleet'], ['hours', 'Operating Hours'], ['fuel', 'Fuel & Fluids'],
                ['location', 'Location & Movement'], ['faults', 'Fault Codes & Events'], ['source', 'API Source Data'], ['fuel_events', 'Fuel Consumption Events']];
            window.calls = [];
            window.frappe = {
                pages: { 'machine-iot-api': {} },
                model: { with_doctype: (_name, callback) => callback() },
                ui: {
                    make_app_page: ({ parent }) => ({ body: parent }),
                    form: { make_control: ({parent, df}) => {
                        const input = $('<' + (df.fieldtype === 'Select' ? 'select' : 'input') + '>')
                            .attr('data-fieldname', df.fieldname).appendTo(parent);
                        if (df.fieldtype === 'Select') {
                            df.options.split('\n').forEach(value => $('<option>').val(value).text(value).appendTo(input));
                        }
                        input.on('input change', () => df.onchange());
                        return {$input: input, refresh() {}, get_value: () => input.val(),
                            set_value(value) { input.val(value); df.onchange(); }};
                    }}
                },
                call(options) {
                    calls.push({ method: options.method, args: options.args });
                    if (options.method.endsWith('get_catalogue')) {
                        options.callback({ message: { BELL: labels.map(([key, label]) => ({ key, label })),
                            KOBELCO: [{key: 'fleet', label: 'Machine & Fleet'}], MPI: [{key: 'fleet', label: 'Machine & Fleet'}] } });
                    } else if (options.method.endsWith('get_filter_options')) {
                        options.callback({message:{sites:['Mine','Other']}});
                    } else if (options.method.endsWith('get_record')) {
                        options.callback({ message: { doctype: 'Bell Operating Hours Reading',
                            record: { name: 'reading', fleet_number: 'IS1', data_quality: 'Missing previous reading', retrieved_at: '2026-11-26 18:05:00 SAST' }, raw: {} } });
                    } else {
                        const kind = options.args.dataset;
                        options.callback({ message: { label: kind, doctype: 'Bell history', has_more: false, start: 0, total: 1, has_previous: false, next_start: null,
                            summary:{machines_reporting:1,total_hours:18,day_hours:10,night_hours:8,diesel_usage:{litre:20},failed_imports:0,stale_measurements:0},
                            comparison:[{fleet_number:'IS1',day_hours:10,night_hours:8,difference:2}],
                            note: kind === 'hours' || kind === 'fuel' ? 'All times SAST. Latest recorded measurement.' : '',
                            fields: kind === 'hours' ? [{fieldname:'shift_date',label:'Date'}, {fieldname: 'fleet_number', label: 'Fleet Number'}, {fieldname: 'day_hours', label: 'End of Day Shift Machine Hours'}, {fieldname:'night_hours',label:'End of Night Shift Machine Hours'}, {fieldname:'total_hours',label:'Total Machine Hours'}]
                                : [{fieldname: 'fleet_number', label: 'Fleet Number'}, {fieldname: 'fuel_consumed', label: 'Diesel Used (Last 24 Hours)'}, {fieldname: 'measurement_timestamp', label: 'Bell Measurement Time'}],
                            rows: [{name: 'reading', shift_date: '2026-11-26', fleet_number: '<IS1>', day_hours: 'Missing', night_hours: 'Failed', total_hours: null, fuel_consumed: 0, data_quality: 'Missing previous reading', measurement_timestamp: '2026-11-26 06:00:00 SAST', ...(kind === 'hours' ? window.hourOverrides : {})}] } });
                    }
                }
            };
        });
        await page.addScriptTag({ path: path.join(pageDir, 'machine_iot_api.js') });
        await page.evaluate(() => frappe.pages['machine-iot-api'].on_page_load(document.querySelector('#wrapper')));
        assert.deepEqual(await page.locator('.mio-tab').allTextContents(), ['BELL', 'KOBELCO', 'MPI', 'CTRACK', 'CAT', 'VOLVO']);
        assert.equal(await page.locator('.mio-dataset').count(), 7);
        await page.locator('[data-dataset="hours"]').click();
        assert.deepEqual(
            await page.locator('thead th').allTextContents(),
            ['Date', 'Fleet Number', 'Shift Machine Hours', 'Total Machine Hours']
        );
        assert.equal(await page.locator('.mio-date-group strong').textContent(), '26 November 2026');
        assert.ok(await page.locator('#mio-hours-legend').isVisible());

        const hourCells = page.locator('tr[data-name="reading"] td');
        assert.equal(await hourCells.nth(0).textContent(), '2026-11-26');
        assert.equal(await hourCells.nth(1).textContent(), '<IS1>');
        assert.ok(await page.locator('#mio-note').isVisible());
        assert.equal(await page.locator('#mio-table .mio-shift-missing').textContent(), 'Missing');
        assert.equal(await page.locator('#mio-table .mio-shift-failed').textContent(), 'Failed');
        assert.equal(await page.locator('#mio-table .mio-shift-missing').evaluate(el => getComputedStyle(el).color),'rgb(185, 28, 28)');
        assert.equal(await page.locator('#mio-table .mio-shift-failed').evaluate(el => getComputedStyle(el).color),'rgb(154, 52, 18)');
        assert.equal(await hourCells.nth(3).textContent(),'—');
        assert.equal(await page.locator('.mio-quality').count(),0);
        await page.locator('tr[data-name]').click();
        assert.ok((await page.locator('#mio-details').textContent()).includes('2026-11-26 18:05:00 SAST'));
        await page.evaluate(() => { window.hourOverrides = {day_hours:'Failed',night_hours:'Missing'}; });
        await page.locator('#mio-refresh').click();
        assert.equal(await hourCells.nth(2).locator('.mio-shift-failed').textContent(),'Failed');
        assert.equal(await hourCells.nth(2).locator('.mio-shift-missing').textContent(),'Missing');
        await page.evaluate(() => { window.hourOverrides = {day_hours:10,night_hours:0,total_hours:10}; });
        await page.locator('#mio-refresh').click();
        assert.equal(await hourCells.nth(2).locator('.mio-day-value').textContent(),'10.00');
        assert.equal(await hourCells.nth(2).locator('.mio-night-value').textContent(),'0.00');
        assert.equal(await hourCells.nth(3).textContent(),'10.00');
        assert.equal(await page.locator('tr[data-name] .mio-shift-badge').count(),0);
        await page.evaluate(() => { window.hourOverrides = undefined; });
        await page.locator('[data-fieldname="fleet_number"]').fill('IS1');
        await page.locator('[data-fieldname="fleet_number"]').press('Enter');
        assert.equal(await page.evaluate(() => calls.at(-1).args.filters.fleet_number), 'IS1');
        await page.locator('[data-dataset="fuel"]').click();
        assert.equal(await page.locator('tbody td').nth(2).textContent(), '0');
        assert.ok((await page.locator('#mio-table tbody').textContent()).includes('SAST'));
        assert.equal(await page.locator('[style]').count(), 0);
        await page.locator('[data-fieldname="date_from"]').fill('2026-11-25');
        await page.locator('[data-fieldname="date_to"]').fill('2026-11-26');
        await page.locator('[data-fieldname="site"]').fill('Mine');
        await page.locator('[data-fieldname="shift"]').selectOption('Night');
        await page.locator('[data-fieldname="import_status"]').selectOption('Stale');
        await page.locator('[data-fieldname="fleet_number"]').fill('IS1');
        await page.locator('[data-fieldname="fleet_number"]').press('Enter');
        assert.equal(await page.locator('.mio-card').count(),7);
        await page.evaluate(() => { window.open = url => { window.exportUrl = url; }; });
        await page.locator('#mio-export').click();
        assert.equal(await page.evaluate(() => JSON.parse(new URL(exportUrl,'https://example.test').searchParams.get('filters')).shift),'Night');
        assert.equal(await page.locator('.mio-card').count(),7);
        await page.locator('[data-oem="KOBELCO"]').click();
        assert.equal(await page.evaluate(() => calls.at(-1).args.oem), 'KOBELCO');
        assert.equal(await page.locator('[data-fieldname="shift"]').inputValue(),'Night');
        assert.equal(await page.locator('[data-fieldname="fleet_number"]').inputValue(),'IS1');
        assert.equal(await page.evaluate(() => calls.at(-1).args.filters.site),'Mine');
        assert.equal(await page.locator('#mio-note').isVisible(), false);
        await page.locator('[data-oem="CTRACK"]').click();
        assert.ok((await page.locator('#mio-table').textContent()).includes('No stored data'));
        await page.locator('[data-oem="BELL"]').click();
        await page.locator('[data-dataset="hours"]').click();
        await page.locator('#mio-clear-filters').click();
        assert.equal(await page.locator('[data-fieldname="date_from"]').inputValue(),'');
        assert.equal(await page.locator('[data-fieldname="shift"]').inputValue(),'All');
        assert.equal(await page.evaluate(() => calls.at(-1).args.filters.fleet_number),'');
        await page.setViewportSize({width: 390, height: 844});
        assert.equal(await page.locator('.mio-layout').evaluate(el => getComputedStyle(el).gridTemplateColumns.split(' ').length), 1);
        assert.deepEqual(errors, []);
        console.log('Machine IoT browser checks passed: tabs, datasets, missing/zero values, escaping, details, search, OEM routes, CSS, mobile.');
    } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
