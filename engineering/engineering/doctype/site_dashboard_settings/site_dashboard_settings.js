async function show_mpp_period(frm, fill_override) {
    const site = frm.doc.site;
    const request = (frm.site_dashboard_period_request || 0) + 1;
    frm.site_dashboard_period_request = request;
    const label = frm.fields_dict.mpp_period.$wrapper.empty();

    if (!site) return;
    label.text(__("Looking up the current MPP period…"));
    try {
        const period = await frappe.xcall(
            "engineering.engineering.doctype.site_dashboard_settings.site_dashboard_settings.get_current_period",
            { site }
        );
        if (request !== frm.site_dashboard_period_request) return;
        if (!period) {
            label.text(__("No accessible MPP period covers today for this site."));
            return;
        }

        label.text(__("Current MPP period: {0} to {1}", [
            frappe.datetime.str_to_user(period.from_date),
            frappe.datetime.str_to_user(period.to_date),
        ]));
        if (fill_override && frm.doc.override_dates) {
            const dates = {};
            if (!frm.doc.from_date) dates.from_date = period.from_date;
            if (!frm.doc.to_date) dates.to_date = period.to_date;
            if (Object.keys(dates).length) await frm.set_value(dates);
        }
    } catch {
        if (request === frm.site_dashboard_period_request) {
            label.text(__("The current MPP period could not be loaded."));
        }
    }
}

frappe.ui.form.on("Site Dashboard Settings", {
    refresh(frm) {
        show_mpp_period(frm);
    },
    site(frm) {
        show_mpp_period(frm);
    },
    override_dates(frm) {
        show_mpp_period(frm, true);
    },
});
