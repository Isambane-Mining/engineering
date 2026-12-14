(() => {
    const route = "site-dashboard";
    const method = "engineering.engineering.page.site_dashboard.site_dashboard.get_dashboard_data";
    const rotationMs = 30 * 60 * 1000;
    const refreshMs = 5 * 60 * 1000;
    const dash = "—";
    const fleetGroups = [["Excavators", "excavators"], ["Dozers", "dozers"], ["ADTs", "adts"]];
    const views = ["Performance overview", "Operations briefing"];
    const escape = (value) => frappe.utils.escape_html(String(value ?? ""));
    const t = (label, args) => escape(__(label, args));
    const date = (value) => value ? frappe.datetime.str_to_user(value) : dash;
    const formatters = [0, 1, 2].map((digits) => new Intl.NumberFormat(undefined, { maximumFractionDigits: digits }));
    const shortDate = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
    const number = (value, digits = 0) => Number.isFinite(value) ? formatters[digits].format(value) : dash;
    const percent = (ratio) => Number.isFinite(ratio) ? `${number(ratio * 100, 1)}%` : dash;
    const signed = (value, digits = 0) => Number.isFinite(value) && value > 0
        ? `+${number(value, digits)}` : number(value, digits);

    // Frappe's report summary card; colour is "green", "red" or "" (the summary-value colours).
    function metric(label, value, unit = "", color = "") {
        const suffix = value === dash || !unit ? "" : ` ${t(unit)}`;
        return `<div class="summary-item"><span class="summary-label">${t(label)}</span>
            <div class="summary-value ${value === dash ? "text-muted" : color}">${escape(value)}${suffix}</div></div>`;
    }

    const summary = (items) => `<div class="report-summary">${items.join("")}</div>`;
    const muted = (text) => `<p class="text-muted small">${text}</p>`;
    const empty = (message) => `<p class="text-muted">${t(message)}</p>`;

    function panel(title, content) {
        return `<section class="frappe-card"><h5>${t(title)}</h5>${content}</section>`;
    }

    function table(headings, rows) {
        const head = headings.map((label) => `<th>${t(label)}</th>`).join("");
        const body = rows.map((cells) => `<tr>${cells.map((cell) => `<td>${cell}</td>`).join("")}</tr>`).join("");
        return `<table class="table table-bordered"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
    }

    const colored = (value, color) => color ? `<span class="${color === "red" ? "text-danger" : "text-success"}">${escape(value)}</span>` : escape(value);

    function viewHeading(title, detail) {
        return `<div class="site-dashboard-heading"><h4>${t(title)}</h4><span class="text-muted">${detail}</span></div>`;
    }

    function production(data) {
        const variance = data.variance < 0 ? "red" : "";
        const achievement = Number.isFinite(data.achievement) ? `${number(data.achievement, 2)}%` : dash;
        const snapshot = data.date
            ? t(data.partial ? "{0} · Partial snapshot" : "{0} · Latest daily snapshot", [date(data.date)])
            : t("No daily snapshot available");
        return panel("Production performance", muted(snapshot) + summary([
            metric("Daily actual", number(data.actual), "BCM"),
            metric("Target achievement", achievement, "", variance),
            metric("Daily target", number(data.target), "BCM"),
            metric("Daily variance", signed(data.variance), "BCM", variance),
            metric("Average BCM/h", number(data.bcm_per_hour, 1)),
            metric("Month target", number(data.month_target), "BCM"),
            metric("Month forecast", number(data.month_forecast), "BCM"),
        ]));
    }

    function engineering(data) {
        const target = Number.isFinite(data.availability_target)
            ? t("Availability target {0}", [percent(data.availability_target)]) : t("Availability target unavailable");
        const rows = fleetGroups.map(([label, key]) => {
            const row = data[key] ?? {};
            const below = Number.isFinite(row.availability) && row.availability < data.availability_target;
            const color = Number.isFinite(row.availability) ? (below ? "red" : "green") : "";
            return [t(label), colored(percent(row.availability), color), escape(percent(row.utilisation))];
        });
        return panel("Engineering performance", muted(target)
            + table(["Fleet", "Availability", "Utilisation"], rows)
            + muted(t("Machines in A&U calculation · {0}", [number(data.reporting_fleet)])));
    }

    function overview(data) {
        const safety = data.safety ?? {};
        const announcement = data.announcement_title || data.announcement_message
            ? `<h6>${escape(data.announcement_title)}</h6><p class="site-dashboard-announcement">${escape(data.announcement_message)}</p>`
            : empty("No announcement has been posted.");
        return `${viewHeading(views[0], t("Data through {0}", [date(data.through_date)]))}
            ${panel("Safety performance", summary([
                metric("LTI-free days", number(safety.lti_free_days)),
                metric("Scratch-free days", dash), metric("LTIFR", dash),
                metric("Incidents in period", number(safety.incidents), "", safety.incidents > 0 ? "red" : ""),
            ]))}
            <div class="site-dashboard-row">${production(data.production ?? {})}${engineering(data.engineering ?? {})}</div>
            <div class="site-dashboard-row">${panel("Operator hours and diesel", summary([
                metric("Working hours", number(data.engineering?.working_hours, 1), "h"),
                metric("Diesel issued", number(data.diesel_issued, 1), "L"),
            ]))}
                ${panel("Employee announcements", announcement)}</div>`;
    }

    // frappe.ui.chart config for the production trend; partial days are marked with "*".
    function trendChart(days) {
        return {
            type: "bar",
            height: 240,
            data: {
                labels: days.map(({ date: day, partial }) =>
                    shortDate.format(new Date(`${day}T00:00:00Z`)) + (partial ? " *" : "")),
                datasets: [
                    { name: __("Actual"), values: days.map(({ actual }) => actual ?? 0) },
                    { name: __("Target"), values: days.map(({ target }) => target ?? 0) },
                ],
            },
            axisOptions: { xIsSeries: true },
            barOptions: { spaceRatio: 0.4 },
        };
    }

    function productionTrend(days) {
        if (!days.length) return panel("Production trend", empty("No daily production snapshots are available for this period."));
        const partial = days.some((day) => day.partial) ? ` · ${t("* partial snapshot")}` : "";
        return panel("Production trend", muted(t("{0} to {1} · BCM", [date(days[0].date), date(days.at(-1).date)]) + partial)
            + `<div data-trend-chart></div>`);
    }

    function breakdowns(data) {
        const rows = data.top_breakdowns;
        if (!rows?.length) {
            return panel("Breakdown drivers", empty(rows
                ? "No breakdown hours recorded in the A&U calculation."
                : "Breakdown hours are unavailable for this period."));
        }
        return panel("Breakdown drivers", muted(t("Top machines by breakdown hours during scheduled shifts"))
            + table(["Machine", "Category", "Hours"],
                rows.map(({ fleet, category, hours }) => [escape(fleet), escape(category), escape(number(hours, 1))])));
    }

    function availabilityGaps(target, measured, data) {
        if (!measured.length || !Number.isFinite(target)) {
            return panel("Fleet availability vs target", empty("No availability comparisons are available for this period."));
        }
        const rows = [...measured].sort(([, a], [, b]) => data[a].availability - data[b].availability);
        const cards = rows.map(([label, key]) => {
            const gap = (data[key].availability - target) * 100;
            return metric(label, __("{0} pp", [signed(gap, 1)]), "", gap < 0 ? "red" : "green");
        });
        return panel("Fleet availability vs target",
            muted(t("Percentage-point difference from the {0} availability target", [percent(target)])) + summary(cards));
    }

    function briefing(data) {
        const production = data.production ?? {};
        const engineering = data.engineering ?? {};
        const target = engineering.availability_target;
        const measured = fleetGroups.filter(([, key]) => Number.isFinite(engineering[key]?.availability));
        const below = Number.isFinite(target) ? measured.filter(([, key]) => engineering[key].availability < target) : [];
        const availability = measured.length && Number.isFinite(target)
            ? __("{0} of {1}", [below.length, measured.length]) : dash;
        const breakdown = engineering.top_breakdowns?.[0];
        return `${viewHeading(views[1], t("Data through {0}", [date(data.through_date)]))}
            ${summary([
                metric(production.partial ? "Daily BCM gap · partial" : "Daily BCM gap", signed(production.variance), "BCM",
                    production.variance < 0 ? "red" : ""),
                metric("Fleet groups below availability target", availability, "", below.length ? "red" : ""),
                metric("Top breakdown driver", breakdown?.fleet ?? dash),
            ])}
            <div class="site-dashboard-row">${productionTrend(data.production_trend ?? [])}${breakdowns(engineering)}</div>
            ${availabilityGaps(target, measured, engineering)}`;
    }

    // For the bench-free test (tests/test_site_dashboard.cjs).
    frappe.pages[route].markup = { overview, briefing, trendChart };

    frappe.pages[route].on_page_load = (wrapper) => {
        const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Site dashboard"), single_column: true });
        const board = $(`<div class="site-dashboard">
            <div class="site-dashboard-toolbar" data-controls hidden>
                <div class="btn-group" role="group" aria-label="${t("Dashboard views")}">
                    ${views.map((label, index) => `<button type="button" class="btn btn-xs btn-default" data-view="${index}" aria-pressed="false">${t(label)}</button>`).join("")}
                </div>
                <button type="button" class="btn btn-xs btn-default" data-next aria-label="${t("Next dashboard view")}">${t("Next")}</button>
                <button type="button" class="btn btn-xs btn-default" data-fullscreen hidden>${t("Full screen")}</button>
                <span class="text-muted small">${t("Next view in")} <strong data-countdown role="timer">30:00</strong></span>
            </div>
            <div data-content aria-busy="true"><p class="text-muted" role="status">${t("Loading site performance…")}</p></div>
            <p class="text-muted small" data-footer hidden>${t("Safety first · Zero harm · Every tonne counts")}
                · ${t("— means no available figure")}</p>
        </div>`).appendTo(page.main)[0];
        const content = board.querySelector("[data-content]");
        const controls = board.querySelector("[data-controls]");
        const switches = [...board.querySelectorAll("[data-view]")];
        const countdown = board.querySelector("[data-countdown]");
        const fullscreen = board.querySelector("[data-fullscreen]");
        const footer = board.querySelector("[data-footer]");
        let active = 0;
        let deadline = 0;
        let refreshAt = 0;
        let timer;
        let loading = false;
        let trend = [];
        let chart;
        let settingsAdded = false;

        function drawChart() {
            const target = content.querySelector("[data-trend-chart]");
            if (!target || chart || target.closest("[hidden]")) return;
            chart = frappe.ui.chart(target, frappe.ui.chart.with_classic_palette(trendChart(trend)));
        }

        function displayView() {
            const slides = [...content.querySelectorAll("[data-slide]")];
            const moveFocus = slides.some((slide, index) => index !== active && slide.contains(document.activeElement));
            slides.forEach((slide, index) => { slide.hidden = index !== active; });
            switches.forEach((button, index) => {
                button.setAttribute("aria-pressed", String(index === active));
                button.classList.toggle("active", index === active);
            });
            if (moveFocus) switches[active].focus();
            drawChart();
        }

        function tick() {
            if (frappe.get_route()[0] !== route) {
                clearInterval(timer);
                return;
            }
            if (document.hidden) return;
            const now = Date.now();
            if (!controls.hidden) {
                if (now >= deadline) {
                    const intervals = 1 + Math.floor((now - deadline) / rotationMs);
                    active = (active + intervals) % views.length;
                    deadline += intervals * rotationMs;
                    displayView();
                }
                const remaining = Math.ceil((deadline - now) / 1000);
                const minutes = String(Math.floor(remaining / 60)).padStart(2, "0");
                const seconds = String(remaining % 60).padStart(2, "0");
                countdown.textContent = `${minutes}:${seconds}`;
            }
            if (now >= refreshAt) refresh();
        }

        function render(data) {
            page.set_title(data.site || __("Site dashboard"));
            if (data.from_date) {
                const label = __(data.override_dates ? "Manual dates" : "Current MPP");
                page.set_indicator(`${label}: ${__("{0} to {1}", [date(data.from_date), date(data.to_date)])}`,
                    data.override_dates ? "orange" : "blue");
            } else {
                page.clear_indicator();
            }
            if (data.can_edit && !settingsAdded) {
                settingsAdded = true;
                page.add_menu_item(__("Site Dashboard Settings"), () => frappe.set_route("Form", "Site Dashboard Settings"));
            }
            chart?.destroy();
            chart = null;
            if (data.message) {
                controls.hidden = true;
                footer.hidden = true;
                const actions = data.can_edit
                    ? [{
                        label: __("Open Site Dashboard Settings"), variant: "subtle",
                        onclick: () => frappe.set_route("Form", "Site Dashboard Settings"),
                    }] : [];
                content.replaceChildren(frappe.ui.empty_state({
                    icon: "settings", title: __("Site dashboard"), description: data.message, actions,
                })[0]);
                return;
            }
            if (controls.hidden) deadline = Date.now() + rotationMs;
            controls.hidden = false;
            footer.hidden = false;
            trend = data.production_trend ?? [];
            content.innerHTML = `<section class="site-dashboard-view" data-slide>${overview(data)}</section>
                <section class="site-dashboard-view" data-slide hidden>${briefing(data)}</section>`;
            displayView();
        }

        async function refresh() {
            if (loading) return;
            loading = true;
            refreshAt = Date.now() + refreshMs;
            content.setAttribute("aria-busy", "true");
            try {
                render(await frappe.xcall(method));
                board.querySelector("[data-error]")?.remove();
            } catch {
                const notice = board.querySelector("[data-error]") || document.createElement("p");
                notice.className = "text-danger";
                notice.dataset.error = "";
                notice.setAttribute("role", "alert");
                notice.textContent = __("Site dashboard data could not be refreshed.");
                if (!content.querySelector("[data-slide]")) content.replaceChildren();
                board.insertBefore(notice, content);
            } finally {
                loading = false;
                content.removeAttribute("aria-busy");
            }
        }

        function selectView(index) {
            active = index % views.length;
            deadline = Date.now() + rotationMs;
            displayView();
            tick();
        }

        switches.forEach((button, index) => button.addEventListener("click", () => selectView(index)));
        board.querySelector("[data-next]").addEventListener("click", () => selectView(active + 1));
        if (document.fullscreenEnabled && board.requestFullscreen) {
            fullscreen.hidden = false;
            fullscreen.addEventListener("click", async () => {
                try {
                    if (document.fullscreenElement === board) await document.exitFullscreen();
                    else await board.requestFullscreen();
                } catch {
                    frappe.show_alert({ message: __("Full screen is unavailable in this browser."), indicator: "orange" });
                }
            });
            board.addEventListener("fullscreenchange", () => {
                fullscreen.textContent = document.fullscreenElement === board ? __("Exit full screen") : __("Full screen");
            });
        }

        wrapper.show_site_dashboard = () => {
            clearInterval(timer);
            deadline = Date.now() + rotationMs;
            refresh();
            timer = setInterval(tick, 1000);
        };

        page.add_inner_button(__("Refresh"), refresh);
    };

    frappe.pages[route].on_page_show = (wrapper) => wrapper.show_site_dashboard();
})();
