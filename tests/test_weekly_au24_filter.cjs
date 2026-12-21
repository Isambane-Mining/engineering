const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const source = fs.readFileSync(require("node:path").join(__dirname,
  "../engineering/engineering/page/weekly_availability_/weekly_availability_.js"), "utf8");

function render(saved = {}) {
  const fields = {};
  const timers = [];
  const requests = [];
  const page = {
    add_field(config) {
      let value = config.default;
      return fields[config.fieldname] = {
        config, get_value: () => value, set_value: (next) => { value = next; },
      };
    },
    add_inner_button() {},
  };
  const routes = { "weekly-availability-": {} };
  const element = { appendTo: () => element, text() {} };
  vm.runInNewContext(source, {
    __: (text) => text, $: () => element,
    frappe: {
      pages: routes, ui: { make_app_page: () => page },
      datetime: { get_today: () => "2026-12-18", add_days: (_, days) => days },
      call: (request) => requests.push(request.args.filters),
    },
    localStorage: { getItem: () => JSON.stringify(saved) },
    window: { addEventListener() {} },
    setTimeout: (fn) => timers.push(fn),
    clearTimeout() {},
  });
  routes["weekly-availability-"].on_page_load({});
  timers[0]();
  return { select: fields.asset_ownership, request: requests[0] };
}

test("fresh Weekly A&U filter defaults and submits All Assets", () => {
  const { select, request } = render();
  assert.equal(select.config.options[0], "All Assets");
  assert.equal(select.get_value(), "All Assets");
  assert.equal(request.asset_ownership, "All Assets");
});

test("an explicit saved ownership filter remains selected", () => {
  const { select, request } = render({ asset_ownership: "Suppliers Assets" });
  assert.equal(select.get_value(), "Suppliers Assets");
  assert.equal(request.asset_ownership, "Suppliers Assets");
});
