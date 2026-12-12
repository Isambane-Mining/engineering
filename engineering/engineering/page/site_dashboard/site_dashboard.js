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
    const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
    const shortDate = new Intl.DateTimeFormat(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
    const number = (value, digits = 0) => Number.isFinite(value) ? formatters[digits].format(value) : dash;
    const percent = (ratio) => Number.isFinite(ratio) ? `${number(ratio * 100, 1)}%` : dash;
    const signed = (value, digits = 0) => Number.isFinite(value) && value > 0
        ? `+${number(value, digits)}` : number(value, digits);
    const clamp = (value, maximum) => Math.max(0, Math.min(maximum, value));

    function metric(label, value, unit = "", tone = "") {
        const suffix = value === dash || !unit ? "" : ` <small>${t(unit)}</small>`;
        return `<div class="site-dashboard__metric ${value === dash ? "site-dashboard__missing" : tone}"><dt>${t(label)}</dt>
            <dd>${escape(value)}${suffix}</dd></div>`;
    }

    function panel(title, content, extra = "") {
        return `<section class="site-dashboard__panel ${extra}"><h3>${t(title)}</h3>${content}</section>`;
    }

    function periodLabel(data) {
        if (!data.from_date) return "";
        return `<p class="site-dashboard__period"><span>${t(data.override_dates ? "Manual dates" : "Current MPP")}</span>
            ${t("{0} to {1}", [date(data.from_date), date(data.to_date)])}</p>`;
    }

    function viewHeading(title, detail) {
        return `<div class="site-dashboard__view-heading"><h2>${t(title)}</h2><p>${detail}</p></div>`;
    }

    function progress(value, max, label, tone = "") {
        if (!Number.isFinite(value)) return "";
        return `<progress class="${tone}" max="${max}" value="${clamp(value, max)}" aria-label="${escape(label)}"></progress>`;
    }

    function production(data) {
        const variance = data.variance < 0 ? "site-dashboard__bad" : "";
        const achievement = Number.isFinite(data.achievement) ? `${number(data.achievement, 2)}%` : dash;
        const snapshot = data.date
            ? t(data.partial ? "{0} · Partial snapshot" : "{0} · Latest daily snapshot", [date(data.date)])
            : t("No daily snapshot available");
        const stats = [
            metric("Daily target", number(data.target), "BCM"),
            metric("Daily variance", signed(data.variance), "BCM", variance),
            metric("Average BCM/h", number(data.bcm_per_hour, 1)),
            metric("Month target", number(data.month_target), "BCM"),
            metric("Month forecast", number(data.month_forecast), "BCM"),
        ];
        return panel("Production performance", `
            <p class="site-dashboard__subtext">${snapshot}</p>
            <dl class="site-dashboard__production-key">${metric("Daily actual", number(data.actual), "BCM")}
                ${metric("Target achievement", achievement, "", variance)}</dl>
            ${progress(data.achievement, 100, __("Daily target achievement"), variance)}
            <dl class="site-dashboard__tiles site-dashboard__production-details">${stats.join("")}</dl>`);
    }

    function engineering(data) {
        const target = Number.isFinite(data.availability_target)
            ? t("Availability target {0}", [percent(data.availability_target)]) : t("Availability target unavailable");
        const cards = fleetGroups.map(([label, key]) => {
            const row = data[key] ?? {};
            const below = Number.isFinite(row.availability) && row.availability < data.availability_target;
            const tone = below ? "site-dashboard__bad" : "site-dashboard__good";
            return `<div class="site-dashboard__fleet"><h4>${t(label)}</h4>
                <dl>${metric("Availability", percent(row.availability), "", tone)}</dl>
                ${progress(row.availability, 1, __("{0} availability", [__(label)]), tone)}
                <dl>${metric("Utilisation", percent(row.utilisation))}</dl>
            </div>`;
        });
        return panel("Engineering performance", `<p class="site-dashboard__subtext">${target}</p>
            <div class="site-dashboard__tiles">${cards.join("")}</div>
            <p class="site-dashboard__fleet-count">${t("Machines in A&U calculation · {0}", [number(data.reporting_fleet)])}</p>`);
    }

    function operators(data) {
        const metrics = [
            metric("Working hours", number(data.engineering?.working_hours, 1), "h"),
            metric("Diesel issued", number(data.diesel_issued, 1), "L"),
        ];
        return panel("Operator hours and diesel", `<dl class="site-dashboard__tiles site-dashboard__operator-grid">${metrics.join("")}</dl>`);
    }

    function overview(data) {
        const safety = data.safety ?? {};
        const safetyCards = [
            metric("LTI-free days", number(safety.lti_free_days)),
            metric("Scratch-free days", dash), metric("LTIFR", dash),
            metric("Incidents in period", number(safety.incidents), "", safety.incidents > 0 ? "site-dashboard__bad" : ""),
        ];
        const announcement = data.announcement_title || data.announcement_message
            ? `<h4>${escape(data.announcement_title)}</h4><p class="site-dashboard__announcement">${escape(data.announcement_message)}</p>`
            : `<p class="site-dashboard__subtext">${t("No announcement has been posted.")}</p>`;
        return `${viewHeading(views[0], t("Data through {0}", [date(data.through_date)]))}
            ${panel("Safety performance", `<dl class="site-dashboard__tiles site-dashboard__safety">${safetyCards.join("")}</dl>`)}
            <div class="site-dashboard__row">${production(data.production ?? {})}${engineering(data.engineering ?? {})}</div>
            <div class="site-dashboard__row site-dashboard__row--overview">${operators(data)}
                ${panel("Employee announcements", announcement, "site-dashboard__announcements")}</div>`;
    }

    function productionTrend(days) {
        if (!days.length) return panel("Production trend", `<p class="site-dashboard__empty">${t("No daily production snapshots are available for this period.")}</p>`);
        const maximum = Math.max(1, ...days.flatMap(({ actual, target }) => [actual ?? 0, target ?? 0]));
        const columns = days.map(({ date: day, actual, target, partial }) => {
            const shortDay = shortDate.format(new Date(`${day}T00:00:00Z`));
            const tip = __("{0}. Actual {1} BCM. Target {2} BCM.", [date(day), number(actual), number(target)])
                + (partial ? ` ${__("Partial snapshot.")}` : "");
            return `<li aria-label="${escape(tip)}" title="${escape(tip)}">
                <span class="site-dashboard__trend-value">${escape(Number.isFinite(actual) ? compact.format(actual) : dash)}</span>
                <div class="site-dashboard__bars" aria-hidden="true">
                    ${progress(actual, maximum, "", partial ? "site-dashboard__bar-partial" : "site-dashboard__bar-actual")}
                    ${progress(target, maximum, "", "site-dashboard__bar-target")}
                </div>
                <time datetime="${escape(day)}">${escape(shortDay)}</time>
            </li>`;
        });
        return panel("Production trend", `
            <div class="site-dashboard__chart-meta"><span>${t("{0} to {1} · BCM", [date(days[0].date), date(days.at(-1).date)])}</span>
                <span class="site-dashboard__legend"><span class="site-dashboard__actual-key">${t("Actual")}</span>
                    <span class="site-dashboard__target-key">${t("Target")}</span>
                    <span class="site-dashboard__partial-key">${t("Partial")}</span></span></div>
            <ol class="site-dashboard__trend">${columns.join("")}</ol>`);
    }

    function breakdowns(data) {
        const rows = data.top_breakdowns;
        if (!rows?.length) {
            const message = rows ? "No breakdown hours recorded in the A&U calculation." : "Breakdown hours are unavailable for this period.";
            return panel("Breakdown drivers", `<p class="site-dashboard__empty">${t(message)}</p>`);
        }
        const items = rows.map(({ fleet, category, hours }) => `<li>
            <div class="site-dashboard__breakdown-item"><span><strong>${escape(fleet)}</strong> ${escape(category)}</span>
                <strong>${t("{0} h", [number(hours, 1)])}</strong></div>
            ${progress(hours, rows[0].hours, __("{0}: {1} breakdown hours", [fleet, number(hours, 1)]), "site-dashboard__bad")}
        </li>`);
        return panel("Breakdown drivers", `<p class="site-dashboard__subtext">${t("Top machines by breakdown hours during scheduled shifts")}</p>
            <ol class="site-dashboard__breakdowns">${items.join("")}</ol>`);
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
        const cards = [
            metric(production.partial ? "Daily BCM gap · partial" : "Daily BCM gap", signed(production.variance), "BCM",
                production.variance < 0 ? "site-dashboard__bad" : ""),
            metric("Fleet groups below availability target", availability, "", below.length ? "site-dashboard__bad" : ""),
            metric("Top breakdown driver", breakdown?.fleet ?? dash),
        ];
        return `${viewHeading(views[1], t("Data through {0}", [date(data.through_date)]))}
            <dl class="site-dashboard__tiles site-dashboard__signals">${cards.join("")}</dl>
            <div class="site-dashboard__row site-dashboard__row--briefing">${productionTrend(data.production_trend ?? [])}
                ${breakdowns(engineering)}</div>
            ${engineeringPanel(target, measured, engineering)}`;
    }

    function engineeringPanel(target, measured, data) {
        if (!measured.length || !Number.isFinite(target)) {
            return panel("Fleet availability vs target", `<p class="site-dashboard__empty">${t("No availability comparisons are available for this period.")}</p>`);
        }
        const rows = [...measured].sort(([, a], [, b]) => data[a].availability - data[b].availability);
        const cards = rows.map(([label, key]) => {
            const gap = (data[key].availability - target) * 100;
            return metric(label, __("{0} pp", [signed(gap, 1)]), "", gap < 0 ? "site-dashboard__bad" : "site-dashboard__good");
        });
        return panel("Fleet availability vs target", `<p class="site-dashboard__subtext">${t("Percentage-point difference from the {0} availability target", [percent(target)])}</p>
            <dl class="site-dashboard__tiles site-dashboard__availability-gaps">${cards.join("")}</dl>`);
    }

    frappe.pages[route].on_page_load = (wrapper) => {
        const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Site dashboard"), single_column: true });
        const board = $(`<div class="site-dashboard">
            <header class="site-dashboard__header">
                <div class="site-dashboard__identity"><span class="site-dashboard__brand">${t("Isambane Mining")}</span>
                    <strong data-site>${t("Site dashboard")}</strong><div data-period></div></div>
                <div class="site-dashboard__tools">
                    <a data-settings href="/app/site-dashboard-settings" hidden>${t("Site Dashboard Settings")}</a>
                    <div data-controls hidden class="site-dashboard__controls">
                        <div class="site-dashboard__switch" role="group" aria-label="${t("Dashboard views")}">
                            ${views.map((label, index) => `<button type="button" data-view="${index}" aria-pressed="false">${t(label)}</button>`).join("")}
                        </div>
                        <button type="button" data-next aria-label="${t("Next dashboard view")}">${t("Next")} <span aria-hidden="true">→</span></button>
                        <button type="button" data-fullscreen hidden>${t("Full screen")}</button>
                        <div class="site-dashboard__countdown"><span>${t("Next view in")}</span>
                            <strong data-countdown role="timer">30:00</strong></div>
                    </div>
                </div>
            </header>
            <div data-content aria-busy="true"><p class="site-dashboard__notice" role="status">${t("Loading site performance…")}</p></div>
            <footer class="site-dashboard__footer"><strong>${t("Safety first · Zero harm · Every tonne counts")}</strong>
                <span>${t("— means no available figure")}</span></footer>
        </div>`).appendTo(page.main)[0];
        const content = board.querySelector("[data-content]");
        const controls = board.querySelector("[data-controls]");
        const switches = [...board.querySelectorAll("[data-view]")];
        const countdown = board.querySelector("[data-countdown]");
        const fullscreen = board.querySelector("[data-fullscreen]");
        let active = 0;
        let deadline = 0;
        let refreshAt = 0;
        let timer;
        let loading = false;

        function displayView() {
            const slides = [...content.querySelectorAll("[data-slide]")];
            const moveFocus = slides.some((slide, index) => index !== active && slide.contains(document.activeElement));
            slides.forEach((slide, index) => { slide.hidden = index !== active; });
            switches.forEach((button, index) => button.setAttribute("aria-pressed", String(index === active)));
            if (moveFocus) switches[active].focus();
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
            board.querySelector("[data-site]").textContent = data.site || __("Site dashboard");
            board.querySelector("[data-period]").innerHTML = periodLabel(data);
            board.querySelector("[data-settings]").hidden = !data.can_edit;
            if (data.message) {
                controls.hidden = true;
                content.innerHTML = `<p class="site-dashboard__notice" role="status">${escape(data.message)}</p>`;
                return;
            }
            if (controls.hidden) deadline = Date.now() + rotationMs;
            controls.hidden = false;
            content.innerHTML = `<section class="site-dashboard__view" data-slide>${overview(data)}</section>
                <section class="site-dashboard__view" data-slide hidden>${briefing(data)}</section>`;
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
                notice.className = "site-dashboard__notice";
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
