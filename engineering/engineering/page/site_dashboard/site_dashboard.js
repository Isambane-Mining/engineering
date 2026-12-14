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
    const tone = (bad) => bad ? "bad" : "";

    // One .eng-stat; mods are eng-stat modifiers ("lg", "good", "bad", "flag", ...).
    function stat(label, value, unit = "", ...mods) {
        const classes = ["eng-stat", ...(value === dash ? ["muted"] : mods).filter(Boolean).map((mod) => `eng-stat--${mod}`)];
        const suffix = value === dash || !unit ? "" : ` <small>${t(unit)}</small>`;
        return `<div class="${classes.join(" ")}"><dt>${t(label)}</dt><dd>${escape(value)}${suffix}</dd></div>`;
    }

    const stats = (items, columns = "") =>
        `<dl class="eng-stat-grid${columns ? ` eng-stat-grid--${columns}` : ""}">${items.join("")}</dl>`;
    const note = (text) => `<p class="eng-note">${text}</p>`;
    const empty = (message) => `<p class="eng-empty">${t(message)}</p>`;

    function panel(title, content, mod = "") {
        return `<section class="eng-panel${mod ? ` eng-panel--${mod}` : ""}"><h3>${t(title)}</h3>${content}</section>`;
    }

    function meter(value, max, label, mod = "") {
        if (!Number.isFinite(value)) return "";
        return `<progress class="eng-meter${mod ? ` eng-meter--${mod}` : ""}" max="${max}" value="${clamp(value, max)}"
            aria-label="${escape(label)}"></progress>`;
    }

    function sectionHeading(title, detail) {
        return `<div class="eng-section-heading"><h2>${t(title)}</h2><p>${detail}</p></div>`;
    }

    function production(data) {
        const bad = data.variance < 0;
        const achievement = Number.isFinite(data.achievement) ? `${number(data.achievement, 2)}%` : dash;
        const snapshot = data.date
            ? t(data.partial ? "{0} · Partial snapshot" : "{0} · Latest daily snapshot", [date(data.date)])
            : t("No daily snapshot available");
        return panel("Production performance", note(snapshot)
            + stats([
                stat("Daily actual", number(data.actual), "BCM", "lg"),
                stat("Target achievement", achievement, "", "lg", tone(bad)),
            ], 2)
            + meter(data.achievement, 100, __("Daily target achievement"), bad ? "bad" : "")
            + stats([
                stat("Daily target", number(data.target), "BCM", "sm"),
                stat("Daily variance", signed(data.variance), "BCM", "sm", tone(bad)),
                stat("Average BCM/h", number(data.bcm_per_hour, 1), "", "sm"),
                stat("Month target", number(data.month_target), "BCM", "sm"),
                stat("Month forecast", number(data.month_forecast), "BCM", "sm"),
            ], 5));
    }

    function engineering(data) {
        const target = Number.isFinite(data.availability_target)
            ? t("Availability target {0}", [percent(data.availability_target)]) : t("Availability target unavailable");
        const cards = fleetGroups.map(([label, key]) => {
            const row = data[key] ?? {};
            const below = Number.isFinite(row.availability) && row.availability < data.availability_target;
            const mod = below ? "bad" : "good";
            return `<div class="eng-stat"><h4>${t(label)}</h4>
                <dl>${stat("Availability", percent(row.availability), "", "plain", mod)}</dl>
                ${meter(row.availability, 1, __("{0} availability", [__(label)]), mod)}
                <dl>${stat("Utilisation", percent(row.utilisation), "", "plain")}</dl>
            </div>`;
        });
        return panel("Engineering performance", note(target)
            + `<div class="eng-stat-grid eng-stat-grid--3">${cards.join("")}</div>`
            + note(t("Machines in A&U calculation · {0}", [number(data.reporting_fleet)])));
    }

    function overview(data) {
        const safety = data.safety ?? {};
        const announcement = data.announcement_title || data.announcement_message
            ? `<h4>${escape(data.announcement_title)}</h4><p class="eng-note">${escape(data.announcement_message)}</p>`
            : note(t("No announcement has been posted."));
        return `${sectionHeading(views[0], t("Data through {0}", [date(data.through_date)]))}
            ${panel("Safety performance", stats([
                stat("LTI-free days", number(safety.lti_free_days), "", "lg", "good"),
                stat("Scratch-free days", dash, "", "lg"),
                stat("LTIFR", dash, "", "lg"),
                stat("Incidents in period", number(safety.incidents), "", "lg", safety.incidents > 0 ? "bad" : "good"),
            ], 4))}
            <div class="eng-row">${production(data.production ?? {})}${engineering(data.engineering ?? {})}</div>
            <div class="eng-row eng-row--2-1">${panel("Operator hours and diesel", stats([
                stat("Working hours", number(data.engineering?.working_hours, 1), "h", "sm"),
                stat("Diesel issued", number(data.diesel_issued, 1), "L", "sm"),
            ], 2))}
                ${panel("Employee announcements", announcement, "accent")}</div>`;
    }

    // SVG path through the points that have a value; a missing value breaks the line.
    function linePath(values, y) {
        let pen = "M";
        return values.map((value, index) => {
            if (!Number.isFinite(value)) {
                pen = "M";
                return "";
            }
            const step = `${pen}${index * 100 + 50} ${y(value)}`;
            pen = "L";
            return step;
        }).filter(Boolean).join(" ");
    }

    function productionTrend(days) {
        if (!days.length) return panel("Production trend", empty("No daily production snapshots are available for this period."));
        const maximum = Math.max(1, ...days.flatMap(({ actual, target }) => [actual ?? 0, target ?? 0]));
        const y = (value) => Math.round((100 - (clamp(value, maximum) / maximum) * 92) * 10) / 10;
        const actuals = days.map(({ actual }) => actual);
        const points = days.map(({ actual, partial }, index) => Number.isFinite(actual)
            ? `<path class="eng-line-chart__point eng-line-chart__point--${partial ? "partial" : "actual"}"
                d="M${index * 100 + 50} ${y(actual)} h0" vector-effect="non-scaling-stroke"></path>` : "");
        const labels = days.map(({ date: day, actual, target, partial }) => {
            const tip = __("{0}. Actual {1} BCM. Target {2} BCM.", [date(day), number(actual), number(target)])
                + (partial ? ` ${__("Partial snapshot.")}` : "");
            return `<li title="${escape(tip)}" aria-label="${escape(tip)}">
                <span class="eng-columns__value">${escape(Number.isFinite(actual) ? compact.format(actual) : dash)}</span>
                <time datetime="${escape(day)}">${escape(shortDate.format(new Date(`${day}T00:00:00Z`)))}</time>
            </li>`;
        });
        return panel("Production trend", `
            <div class="eng-chart-meta"><span>${t("{0} to {1} · BCM", [date(days[0].date), date(days.at(-1).date)])}</span>
                <span class="eng-legend"><span class="eng-legend__item eng-legend__item--actual">${t("Actual")}</span>
                    <span class="eng-legend__item eng-legend__item--target">${t("Target")}</span>
                    <span class="eng-legend__item eng-legend__item--partial">${t("Partial")}</span></span></div>
            <div class="eng-line-chart" aria-hidden="true">
                <svg viewBox="0 0 ${days.length * 100} 100" preserveAspectRatio="none">
                    <path class="eng-line-chart__series eng-line-chart__series--target"
                        d="${linePath(days.map(({ target }) => target), y)}" vector-effect="non-scaling-stroke"></path>
                    <path class="eng-line-chart__series eng-line-chart__series--actual"
                        d="${linePath(actuals, y)}" vector-effect="non-scaling-stroke"></path>
                    ${points.join("")}
                </svg>
            </div>
            <ol class="eng-columns">${labels.join("")}</ol>`);
    }

    function breakdowns(data) {
        const rows = data.top_breakdowns;
        if (!rows?.length) {
            return panel("Breakdown drivers", empty(rows
                ? "No breakdown hours recorded in the A&U calculation."
                : "Breakdown hours are unavailable for this period."));
        }
        const items = rows.map(({ fleet, category, hours }) => `<li>
            <div class="eng-rank-list__item"><span><strong>${escape(fleet)}</strong> ${escape(category)}</span>
                <strong>${t("{0} h", [number(hours, 1)])}</strong></div>
            ${meter(hours, rows[0].hours, __("{0}: {1} breakdown hours", [fleet, number(hours, 1)]), "bad")}
        </li>`);
        return panel("Breakdown drivers", note(t("Top machines by breakdown hours during scheduled shifts"))
            + `<ol class="eng-rank-list">${items.join("")}</ol>`);
    }

    function availabilityGaps(target, measured, data) {
        if (!measured.length || !Number.isFinite(target)) {
            return panel("Fleet availability vs target", empty("No availability comparisons are available for this period."));
        }
        const rows = [...measured].sort(([, a], [, b]) => data[a].availability - data[b].availability);
        const cards = rows.map(([label, key]) => {
            const gap = (data[key].availability - target) * 100;
            return stat(label, __("{0} pp", [signed(gap, 1)]), "", "lg", "flag", gap < 0 ? "bad" : "good");
        });
        return panel("Fleet availability vs target",
            note(t("Percentage-point difference from the {0} availability target", [percent(target)])) + stats(cards, 3));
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
        return `${sectionHeading(views[1], t("Data through {0}", [date(data.through_date)]))}
            ${stats([
                stat(production.partial ? "Daily BCM gap · partial" : "Daily BCM gap", signed(production.variance), "BCM",
                    "lg", "flag", tone(production.variance < 0)),
                stat("Fleet groups below availability target", availability, "", "lg", "flag", tone(below.length)),
                stat("Top breakdown driver", breakdown?.fleet ?? dash, "", "lg", "flag"),
            ], 3)}
            <div class="eng-row eng-row--3-2">${productionTrend(data.production_trend ?? [])}${breakdowns(engineering)}</div>
            ${availabilityGaps(target, measured, engineering)}`;
    }

    // For the bench-free test (tests/test_site_dashboard.cjs).
    frappe.pages[route].markup = { overview, briefing };

    frappe.pages[route].on_page_load = (wrapper) => {
        const page = frappe.ui.make_app_page({ parent: wrapper, title: __("Site dashboard"), single_column: true });
        const board = $(`<div class="eng-board">
            <header class="eng-board-header">
                <div class="eng-board-header__identity">
                    <span class="eng-board-header__brand">${t("Isambane Mining")}</span>
                    <strong class="eng-board-header__title" data-site>${t("Site dashboard")}</strong>
                    <div class="eng-board-header__meta" data-period></div>
                </div>
                <div class="eng-board-header__tools">
                    <a data-settings href="/app/site-dashboard-settings" hidden>${t("Site Dashboard Settings")}</a>
                    <div class="eng-toolbar" data-controls hidden>
                        <div class="eng-segmented" role="group" aria-label="${t("Dashboard views")}">
                            ${views.map((label, index) => `<button type="button" class="btn btn-xs btn-default" data-view="${index}" aria-pressed="false">${t(label)}</button>`).join("")}
                        </div>
                        <button type="button" class="btn btn-xs btn-default" data-next aria-label="${t("Next dashboard view")}">${t("Next")} <span aria-hidden="true">→</span></button>
                        <button type="button" class="btn btn-xs btn-default" data-fullscreen hidden>${t("Full screen")}</button>
                        <div class="eng-countdown"><span>${t("Next view in")}</span>
                            <strong data-countdown role="timer">30:00</strong></div>
                    </div>
                </div>
            </header>
            <div data-content aria-busy="true"><p class="eng-empty" role="status">${t("Loading site performance…")}</p></div>
            <footer class="eng-board-footer" data-footer hidden><strong>${t("Safety first · Zero harm · Every tonne counts")}</strong>
                <span>${t("— means no available figure")}</span></footer>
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

        function displayView() {
            const slides = [...content.querySelectorAll("[data-slide]")];
            const moveFocus = slides.some((slide, index) => index !== active && slide.contains(document.activeElement));
            slides.forEach((slide, index) => { slide.hidden = index !== active; });
            switches.forEach((button, index) => {
                button.setAttribute("aria-pressed", String(index === active));
                button.classList.toggle("btn-primary", index === active);
                button.classList.toggle("btn-default", index !== active);
            });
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
            board.querySelector("[data-period]").innerHTML = data.from_date
                ? `<span class="eng-chip">${t(data.override_dates ? "Manual dates" : "Current MPP")}</span>
                    ${t("{0} to {1}", [date(data.from_date), date(data.to_date)])}` : "";
            board.querySelector("[data-settings]").hidden = !data.can_edit;
            if (data.message) {
                controls.hidden = true;
                footer.hidden = true;
                content.innerHTML = `<p class="eng-empty" role="status">${escape(data.message)}</p>`;
                return;
            }
            if (controls.hidden) deadline = Date.now() + rotationMs;
            controls.hidden = false;
            footer.hidden = false;
            content.innerHTML = `<section class="eng-stack" data-slide>${overview(data)}</section>
                <section class="eng-stack" data-slide hidden>${briefing(data)}</section>`;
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
                notice.className = "eng-empty";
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
