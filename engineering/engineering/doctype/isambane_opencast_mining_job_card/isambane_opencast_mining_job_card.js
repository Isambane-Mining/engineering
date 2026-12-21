// Copyright (c) 2026, Isambane Mining and contributors
// For license information, please see license.txt

// A job card says what work to do on a machine; Mechanical Service Reports linked to it record
// the work done. Opened from a fault card in Top Risk Machines or the Machine Report, it comes
// with the machine, site and fault filled in.
frappe.provide("engineering");

engineering.job_card = (() => {
	const DOCTYPE = "Isambane Opencast Mining Job Card";
	const PRINT_FORMAT = "Isambane Job Card";
	const MSR = "Mechanical Service Report";

	function print_job_card(frm) {
		const query = new URLSearchParams({
			doctype: DOCTYPE,
			name: frm.doc.name,
			format: PRINT_FORMAT,
			trigger_print: 1,
		});
		window.open(`/printview?${query}`, "_blank", "noopener");
	}

	// The big print button above the form; a new job card has to be saved first.
	function render_print_button(frm) {
		const wrapper = frm.get_field("print_button").$wrapper;
		if (frm.is_new()) {
			wrapper.html(`<p class="text-muted">${__("Save the job card to print it.")}</p>`);
			return;
		}
		wrapper.html(
			`<button type="button" class="btn btn-primary btn-lg btn-block">${frappe.utils.icon("printer", "md")} ${__("Print Job Card")}</button>`
		);
		wrapper.find("button").on("click", () => print_job_card(frm));
	}

	// A new MSR on this job card, with what the two share filled in.
	function new_msr(frm) {
		const doc = frm.doc;
		frappe.new_doc(MSR, {
			job_card_number: doc.name,
			site: doc.site,
			asset: doc.asset,
			service_breakdown: doc.service_breakdown,
			current_hours: doc.current_hours,
			service_interval: doc.service_interval,
			description_of_breakdown: doc.description_of_breakdown,
			artisan_employee_code: doc.artisan_employee_code,
			plant_manager_forman_code: doc.plant_manager_forman_code,
			outsourced_supplier: doc.outsourced_supplier,
			outsourced: doc.outsourced_supplier ? "Yes" : "No",
		});
	}

	return { DOCTYPE, PRINT_FORMAT, MSR, print_job_card, render_print_button, new_msr };
})();

frappe.ui.form.on(engineering.job_card.DOCTYPE, {
	refresh(frm) {
		engineering.job_card.render_print_button(frm);
		if (!frm.is_new() && frappe.model.can_create(engineering.job_card.MSR)) {
			frm.add_custom_button(__("New MSR"), () => engineering.job_card.new_msr(frm));
		}
	},
});
