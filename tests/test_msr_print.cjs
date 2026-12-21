// Bench-free test for the MSR's Print button: node --test tests/test_msr_print.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

const SCRIPT = fs.readFileSync(
	`${__dirname}/../engineering/engineering/doctype/mechanical_service_report/mechanical_service_report.js`,
	"utf8"
);

const FIELDS = {
	site: { fieldname: "site", fieldtype: "Link", label: "Site", options: "Location", reqd: 1 },
	artisan_employee_code: { fieldname: "artisan_employee_code", fieldtype: "Link", label: "Artisan", options: "Employee", reqd: 1 },
	outsourced: { fieldname: "outsourced", fieldtype: "Select", label: "Outsourced", options: "\nNo\nYes", reqd: 1 },
	current_hours: { fieldname: "current_hours", fieldtype: "Float", label: "Current Hours", reqd: 1 },
	priority: { fieldname: "priority", fieldtype: "Select", label: "Priority", options: "\nHigh" },
};

// Runs the form script with a stand-in frappe; returns its functions, a form and what happened.
function load({ doc, is_new = false, dirty = false, save_fails = false }) {
	const calls = { dialogs: [], saves: 0, opened: [] };
	const frappe = {
		ui: {
			form: { on: () => {} },
			Dialog: class {
				constructor(options) {
					this.options = options;
					calls.dialogs.push(this);
				}
				show() {}
				hide() {}
			},
		},
		meta: {
			get_docfield_copy: () => FIELDS,
			get_print_formats: () => ["Mechanical Service Report", "Standard"],
		},
		model: {
			has_value: (doctype, name, fieldname) => ![undefined, null, ""].includes(doc[fieldname]),
			numeric_fieldtypes: ["Int", "Float", "Currency", "Percent"],
		},
		utils: { icon: () => "" },
		msgprint: () => {},
	};
	const frm = {
		doctype: "Mechanical Service Report",
		doc,
		fields_dict: {},
		is_new: () => is_new,
		is_dirty: () => dirty,
		async set_value(values) {
			Object.assign(doc, values);
			dirty = true;
		},
		async save() {
			calls.saves += 1;
			if (!save_fails) {
				is_new = false;
				dirty = false;
				doc.name = doc.name || "TEST-MSR-1";
			}
		},
	};
	const context = {
		frappe,
		__: (text) => text,
		window: { open: (url) => calls.opened.push(url) },
		URLSearchParams,
	};
	vm.runInNewContext(SCRIPT, context);
	return { print_msr: context.print_msr, frm, calls };
}

const printed = (name) =>
	`/printview?doctype=Mechanical+Service+Report&name=${name}&format=Mechanical+Service+Report&trigger_print=1`;
const settle = () => new Promise((resolve) => setImmediate(resolve));

test("empty required fields are asked for in a popup, then the MSR is saved and printed", async () => {
	const { print_msr, frm, calls } = load({ doc: { site: "Test Site", outsourced: "", current_hours: 0 }, is_new: true });
	print_msr(frm);
	const dialog = calls.dialogs[0];
	// Blank, and 0 hours, count as not filled; optional fields aren't asked for.
	assert.deepEqual(
		JSON.parse(JSON.stringify(dialog.options.fields.map((f) => [f.fieldname, f.reqd]))),
		[
			["artisan_employee_code", 1],
			["outsourced", 1],
			["current_hours", 1],
		]
	);
	assert.equal(dialog.options.primary_action_label, "Save and print");
	await dialog.options.primary_action({ artisan_employee_code: "TEST-EMP-1", outsourced: "No", current_hours: 1200 });
	await settle();
	assert.equal(frm.doc.artisan_employee_code, "TEST-EMP-1");
	assert.equal(calls.saves, 1);
	assert.deepEqual(calls.opened, [printed("TEST-MSR-1")]);
});

test("a complete MSR is saved first when it has changes, then printed", async () => {
	const doc = { name: "TEST-MSR-2", site: "S", artisan_employee_code: "E", outsourced: "No", current_hours: 1200 };
	const clean = load({ doc: { ...doc } });
	await clean.print_msr(clean.frm);
	await settle();
	assert.equal(clean.calls.dialogs.length, 0);
	assert.equal(clean.calls.saves, 0);
	assert.deepEqual(clean.calls.opened, [printed("TEST-MSR-2")]);

	const changed = load({ doc: { ...doc }, dirty: true });
	changed.print_msr(changed.frm);
	await settle();
	assert.equal(changed.calls.saves, 1);
	assert.deepEqual(changed.calls.opened, [printed("TEST-MSR-2")]);
});

test("nothing prints when the save fails", async () => {
	const { print_msr, frm, calls } = load({
		doc: { name: "TEST-MSR-3", site: "S", artisan_employee_code: "E", outsourced: "No", current_hours: 1200 },
		dirty: true,
		save_fails: true,
	});
	print_msr(frm);
	await settle();
	assert.equal(calls.saves, 1);
	assert.deepEqual(calls.opened, []);
});
