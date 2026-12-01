const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
let now = 0;
const registrations = [], calls = [], messages = [];
const context = {
    performance: {now: () => now},
    setInterval: fn => fn, clearInterval() {},
    Intl, Date, console,
    __: (s, values) => values ? s.replace('{0}', values[0]) : s,
    frappe: {
        ui: {form: {on: (doctype, handlers) => registrations.push({doctype, handlers})}},
        boot: {time_zone: {user: 'Africa/Johannesburg'}},
        call: options => calls.push(options),
        msgprint: value => messages.push(value),
        utils: {escape_html: value => value}
    }
};
vm.createContext(context);
vm.runInContext(fs.readFileSync('engineering/engineering/doctype/api_bell_settings/api_bell_settings.js', 'utf8'), context);
const refresh = registrations.at(-1).handlers.refresh;
const names = ['test_connection','fetch_fleet','sync_now','pull_fault_codes','pull_fuel_consumption','pull_operating_hours_now'];
function form() {
    const fields = Object.fromEntries(names.map(name => [name, {df: {label: name}, $input: {
        prop(key, value) {this[key] = value;}, text(value) {this.label = value;}
    }}]));
    return {fields_dict: fields, perm: [{write: 1}], doc: {enabled: 1},
        is_dirty: () => false, reload_doc() {this.reloads = (this.reloads || 0) + 1;}};
}
function reply(options, message) {
    options.callback({message}); options.always?.();
}
function state(seconds) {return {server_now: 1000+now/1000,retry_at:1300,retry_after:seconds,active:false};}
const first = form(); context.cur_frm = first;
refresh(first);
assert(names.every(name => first.fields_dict[name].$input.disabled));
reply(calls.shift(), state(240));
assert(names.every(name => first.fields_dict[name].$input.label.endsWith('(4:00)')));
now += 60000; first._bell_timer();
assert(names.every(name => first.fields_dict[name].$input.label.endsWith('(3:00)')));
context.bell_settings_action(first, 'pull_fault_codes', 'Fault Codes');
assert(calls.every(call => call.type !== 'POST'));
reply(calls.shift(), state(180));
// A new form/browser reads the existing deadline rather than starting 300s.
const second = form(); context.cur_frm = second;
refresh(second); reply(calls.shift(), state(180));
assert(names.every(name => second.fields_dict[name].$input.label.endsWith('(3:00)')));
reply({callback: response => context.bell_apply_server_state(second,response.message)}, state(0));
context.bell_settings_action(second, 'test_connection', 'Test Connection');
context.bell_settings_action(second, 'sync_now', 'Sync Now');
assert.equal(calls.filter(call => call.type === 'POST').length, 1);
assert(names.every(name => second.fields_dict[name].$input.disabled));
const post = calls.find(call => call.type === 'POST');
reply(post, {ok:false,blocked:true,status:'cooldown',retry_at:1300,retry_after:300,
    message:'Retry later',manual_state:state(300)});
assert.equal(messages.at(-1).indicator, 'orange');
assert.equal(second.reloads || 0, 0);
context.bell_apply_server_state(second, {...state(0),active:true});
assert(names.every(name => second.fields_dict[name].$input.label.endsWith('(In progress)')));
assert(names.every(name => second.fields_dict[name].$input.disabled));
console.log('PASS: double click, switching, refresh, shared countdown and active-pull UI');
