const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname,
    '../engineering/engineering/page/machine_iot_api/machine_iot_api.js'), 'utf8');
const start = source.indexOf('    function renderBellPairedTable(data) {');
const end = source.indexOf('\n    function ', start + 10);
assert(start >= 0 && end > start, 'Bell paired renderer is present');
const renderer = source.slice(start, end);

function render(rows, dataset = 'payload', filters = {}) {
    let html = '';
    const ui = {
        prop() { return this; }, hide() { return this; }, text() { return this; },
        html(value) { html = value; return this; }
    };
    const context = {
        dataset, $: () => ui, display: value => String(value),
        esc: value => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;')
            .replaceAll('>', '&gt;').replaceAll('"', '&quot;'),
        data: {rows, filters},
    };
    vm.runInNewContext(renderer + '\nrenderBellPairedTable(data);', context);
    return html;
}

const base = {name: 'payload-source', fleet_number: 'IS532', operational_date: '2026-12-03',
    shift: 'Day', payload: 100, payload_timestamp: '2026-12-03 18:00:00 SAST',
    payload_units: 'kilogram', load_count: null, load_count_timestamp: null,
    fetched_at: '2026-12-04 08:00:00 SAST', data_quality: 'OK'};

const loads = {...base, name: 'load-source', shift: 'Night', payload: null,
    payload_timestamp: null, payload_units: null, load_count: 0,
    load_count_timestamp: '2026-12-04 06:00:00 SAST'};
let html = render([base]);
assert(html.includes('100 kg'), 'payload remains visible');
assert(!html.includes('Cumulative Load Count'), 'Payload has no loads column');
assert(html.includes('data-record="payload-source"'));
assert(html.includes('>Recorded</span>'), 'payload has its own status');

html = render([loads], 'loads');
assert(html.includes('Cumulative Load Count'));
assert(!html.includes('Cumulative Payload'), 'Loads has no payload column');
assert(html.includes('>0</button>'), 'zero loads remain valid');
assert(html.includes('data-record="load-source"'));
assert(html.includes('Bell: 2026-12-04 06:00:00 SAST'));
assert(html.includes('>Recorded</span>'), 'loads has its own status');
assert(!html.includes('Stale'), 'historical age alone is not stale');

const olderMeasurementPulledLater = {...base, name: 'late-pull', payload: 999,
    payload_timestamp: '2026-12-03 12:00:00 SAST', fetched_at: '2026-12-05 10:00:00 SAST'};
html = render([base, olderMeasurementPulledLater]);
assert(html.includes('100 kg'));
assert(!html.includes('999 kg'), 'later pull cannot replace a newer measurement');

html = render([{...base, data_quality: 'Stale at pull: Bell measurement older than 24 hours'}]);
assert(html.includes('>Stale at pull</span>'));
html = render([{...base, data_quality: 'Conflicting Bell measurement'}]);
assert(html.includes('>Conflicting reading</span>'));
assert(!html.includes('100 kg'), 'conflicting value is not presented as valid');
html = render([{...base, operational_date: '2026-12-02'}, base]);
assert(html.indexOf('3 December 2026') < html.indexOf('2 December 2026'), 'newest date first');

const levels = [{...base, name: 'fuel', fuel_remaining: 50,
    fuel_remaining_timestamp: '2026-12-03 18:00:00 SAST', def_remaining: null,
    def_remaining_timestamp: null}, {...loads, name: 'def', fuel_remaining: null,
    fuel_remaining_timestamp: null, def_remaining: 0, def_remaining_timestamp: '2026-12-04 06:00:00 SAST'}];
html = render(levels, 'levels');
assert(html.includes('50 %') && html.includes('0 %'), 'independent fuel/DEF readings retained');
console.log('PASS Bell metric renderer: independent readings, source-time ranking, zeroes, dates, warnings and details.');
