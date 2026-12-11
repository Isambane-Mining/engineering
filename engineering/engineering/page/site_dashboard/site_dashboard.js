(() => {
    const route = "site-dashboard";
    const method = "engineering.engineering.page.site_dashboard.site_dashboard.get_dashboard_data";
    const dash = "—";
    const labels = (value) => frappe.utils.escape_html(String(value ?? ""));
    const date = (value) => value ? frappe.datetime.str_to_user(value) : dash;
    const number = (value, digits = 0) => Number.isFinite(value)
        ? new Intl.NumberFormat(undefined, { maximumFractionDigits: digits }).format(value)
        : dash;

    function metric(title, value, unit = "", tone = "") {
        const suffix = value === dash || !unit ? "" : ` <small>${labels(unit)}</small>`;
        return `<div class="site-dashboard__metric ${tone}"><dt>${labels(__(title))}</dt>
            <dd>${labels(value)}${suffix}</dd></div>`;
    }

    function panel(title, content, extra = "") {
        return `<section class="site-dashboard__panel ${extra}"><h2>${labels(__(title))}</h2>${content}</section>`;
    }

    function production(data) {
        const variance = data.variance < 0 ? "site-dashboard__bad" : "";
        const cards = [
            metric("Daily target", number(data.target), "BCM"),
            metric("Daily actual", number(data.actual), "BCM"),
            metric("Variance", number(data.variance), "BCM", variance),
            metric("Average BCM/h", number(data.bcm_per_hour, 1)),
            metric("Month target", number(data.month_target), "BCM"),
            metric("Month forecast", number(data.month_forecast), "BCM"),
        ];
        const date_note = data.date ? `<p>${labels(__("Daily figures for {0}", [date(data.date)]))}
            ${data.partial ? labels(__("· Partial production data")) : ""}</p>` : "";
        const achievement = Number.isFinite(data.achievement)
            ? `<div class="site-dashboard__achievement"><span>${labels(__("Daily target achievement"))}</span>
                <strong>${number(data.achievement, 2)}%</strong></div>
                <progress max="100" value="${Math.max(0, Math.min(100, data.achievement))}"
                    aria-label="${labels(__("Daily target achievement"))}"></progress>` : "";
        return panel("Production performance", `${date_note}<dl class="site-dashboard__tiles">${cards.join("")}</dl>${achievement}`);
    }

    function engineering(data) {
        const percent = (value) => Number.isFinite(value) ? `${number(value * 100, 1)}%` : dash;
        const target = data.availability_target == null ? "" :
            `<p>${labels(__("Availability target: {0}", [percent(data.availability_target)]))}</p>`;
        const cards = [["Excavators", data.excavators], ["Dozers", data.dozers], ["ADTs", data.adts]]
            .map(([label, row]) => `<div class="site-dashboard__fleet">
                <h3>${labels(__(label))}</h3>
                <dl>${metric("Availability", percent(row?.availability))}</dl>
                ${Number.isFinite(row?.availability) ? `<progress max="1" value="${Math.max(0, Math.min(1, row.availability))}"
                    aria-label="${labels(__("{0} availability", [__(label)]))}"></progress>` : ""}
                <dl>${metric("Utilisation", percent(row?.utilisation))}</dl>
            </div>`).join("");
        const fleet = `<p>${labels(__("Machines reporting: {0}", [number(data.reporting_fleet)]))}</p>`;
        return panel("Engineering performance", `${target}<div class="site-dashboard__tiles">${cards}</div>${fleet}`);
    }

    function operators(data) {
        const metrics = [
            metric("Overspeeding", dash), metric("Seat belt violations", dash), metric("Harsh braking", dash),
            metric("Working hours", number(data.engineering?.working_hours, 1), "h"), metric("Idling hours", dash),
            metric("Diesel issued", number(data.diesel_issued, 1), "L"), metric("Expected diesel", dash),
            metric("Diesel over benchmark", dash),
        ];
        return panel("Production operator performance", `<dl class="site-dashboard__tiles">${metrics.join("")}</dl>`);
    }

    function render(data) {
        const settings = data.can_edit
            ? `<a href="/app/site-dashboard-settings">${labels(__("Site Dashboard Settings"))}</a>` : "";
        const period = data.from_date
            ? `<span>${labels(__("{0} to {1}", [date(data.from_date), date(data.to_date)]))}</span>
                <span>${labels(data.override_dates ? __("Manual dates") : __("Current MPP"))}</span>` : "";
        const header = `<header class="site-dashboard__header"><div><strong>${labels(data.site)}</strong>${period}</div>
            ${settings}</header>`;
        if (data.message) return `${header}<p class="site-dashboard__notice" role="status">${labels(data.message)}</p>`;

        const safety = data.safety ?? {};
        const safety_cards = [
            metric("LTI-free days", number(safety.lti_free_days)),
            metric("Scratch-free days", dash), metric("LTIFR", dash),
            metric("Incidents in period", number(safety.incidents)),
        ];
        const announcement = data.announcement_title || data.announcement_message
            ? `<h3>${labels(data.announcement_title)}</h3><p class="site-dashboard__announcement">${labels(data.announcement_message)}</p>`
            : `<p>${labels(__("No announcement has been posted."))}</p>`;
        return `${header}
            ${panel("Safety performance", `<dl class="site-dashboard__tiles site-dashboard__safety">${safety_cards.join("")}</dl>`)}
            <div class="site-dashboard__row">${production(data.production ?? {})}${engineering(data.engineering ?? {})}</div>
            <div class="site-dashboard__row">${operators(data)}${panel("Employee announcements", announcement)}</div>
            <footer class="site-dashboard__footer">
                <span>${labels(__("Data through {0} · — means no available figure", [date(data.through_date)]))}</span>
                <strong>${labels(__("Safety first · Zero harm · Every tonne counts"))}</strong>
            </footer>`;
    }

    frappe.pages[route].on_page_load = (wrapper) => {
        const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Site dashboard"), single_column: true });
        const dashboard = $('<div class="site-dashboard"></div>').appendTo(page.main);
        let loading = false;
        let refresh_timer;

        wrapper.refresh_site_dashboard = async () => {
            if (loading) return;
            loading = true;
            dashboard.attr("aria-busy", "true");
            try {
                dashboard.html(render(await frappe.xcall(method)));
            } catch {
                dashboard.html(`<p class="site-dashboard__notice" role="alert">${labels(__("Site dashboard data could not be loaded."))}</p>`);
            } finally {
                loading = false;
                dashboard.removeAttr("aria-busy");
            }
        };

        wrapper.show_site_dashboard = () => {
            wrapper.refresh_site_dashboard();
            clearInterval(refresh_timer);
            refresh_timer = setInterval(() => {
                if (frappe.get_route()[0] !== route) {
                    clearInterval(refresh_timer);
                } else if (!document.hidden) {
                    wrapper.refresh_site_dashboard();
                }
            }, 5 * 60 * 1000);
        };

        page.add_inner_button(__("Refresh"), wrapper.refresh_site_dashboard);
    };

    frappe.pages[route].on_page_show = (wrapper) => wrapper.show_site_dashboard();
})();
