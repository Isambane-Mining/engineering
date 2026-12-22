(() => {
    const route = "site-dashboard";
    const method = "engineering.engineering.page.site_dashboard.site_dashboard.get_dashboard_data";
    const rotationMs = 30 * 60 * 1000;
    const refreshMs = 5 * 60 * 1000;
    const dash = "—";
    const fleetGroups = [["Excavators", "excavators"], ["Dozers", "dozers"], ["ADTs", "adts"]];
    const views = ["Performance overview", "Operations briefing", "Fleet status", "Trends"];
    // Frappe badge theme for each risk level; down time is graded red / amber / green like its indicator.
    const riskTheme = { Critical: "red", High: "amber" };
    const downTone = { red: "bad", yellow: "warn", green: "good" };
    const badgeTheme = { good: "green", warn: "amber", bad: "red", neutral: "gray" };
    // Below target by no more than the margin is amber, further below is red.
    const availabilityMargin = 0.05;
    const productionMargin = 0.1;
    const findingLength = 48;
    const findingChipCount = 1;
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
    const round = (value) => Math.round(value * 10) / 10;

    // good at or above the target, warn within the margin below it, bad further below; neutral without both.
    function grade(value, target, margin) {
        if (!Number.isFinite(value) || !Number.isFinite(target)) return "neutral";
        if (value >= target) return "good";
        return value >= target - margin ? "warn" : "bad";
    }

    // The fleet group of a category (excavators, dozers, adts), for its colour; "other" for the rest.
    function groupOf(category) {
        const name = String(category ?? "").trim().toLowerCase().replace(/s$/, "").replace(/['’]+$/, "");
        return fleetGroups.find(([, key]) => key === `${name}s`)?.[1] ?? "other";
    }

    // A category with its fleet group's colour swatch in front.
    const tag = (category) => category
        ? `<span class="eng-swatch eng-tone--${groupOf(category)}">${escape(category)}</span>` : "";
    const pill = (label, tone) => frappe.ui.badge.html({ label, theme: badgeTheme[tone] ?? tone, size: "md" });
    // Lucide icon from the desk's sprite, in a tinted square.
    const icon = (name, colour) => `<span class="eng-icon eng-icon--${colour}"><svg class="icon icon-sm" aria-hidden="true">
        <use href="#icon-${name}"></use></svg></span>`;
    const legend = (...items) => `<span class="eng-legend">${items.map(([mod, label]) =>
        `<span class="eng-legend__item eng-legend__item--${mod}">${t(label)}</span>`).join("")}</span>`;

    // One .eng-stat; mods are eng-stat modifiers ("lg", "tint", "good", "bad", ...).
    function stat(label, value, unit = "", ...mods) {
        const classes = ["eng-stat", ...(value === dash ? ["muted"] : mods).filter(Boolean).map((mod) => `eng-stat--${mod}`)];
        const suffix = value === dash || !unit ? "" : ` <small>${t(unit)}</small>`;
        return `<div class="${classes.join(" ")}"><dt>${t(label)}</dt><dd>${escape(value)}${suffix}</dd></div>`;
    }

    const targetNote = (target, digits = 0) => Number.isFinite(target) ? __("target {0}", [number(target, digits)]) : "";
    const stats = (items, columns = "") =>
        `<dl class="eng-stat-grid${columns ? ` eng-stat-grid--${columns}` : ""}">${items.join("")}</dl>`;
    const empty = (message) => `<p class="eng-empty">${t(message)}</p>`;

    // A card with an icon and h3 title; aside sits at the right of the title (pills, legend).
    function panel(title, content, { mod = "", aside = "", glyph = null } = {}) {
        return `<section class="eng-panel${mod ? ` eng-panel--${mod}` : ""}">
            <header class="eng-panel__head">${glyph ? icon(...glyph) : ""}<h3>${t(title)}</h3>
                ${aside ? `<div class="eng-panel__aside">${aside}</div>` : ""}</header>${content}</section>`;
    }

    // A bar from 0 to max in the tone's colour, over a lighter track of the same colour. A 2px gap after the
    // fill marks where it ends; ahead is a lighter fill behind it (the forecast), target a dark tick.
    // Lengths are SVG attributes in % (no CSS in the markup); px heights keep the 4px rounded ends round.
    function bar(value, max, { tone = "neutral", target, ahead, label = "", thin = false } = {}) {
        if (!Number.isFinite(value) || !(max > 0)) return "";
        const [height, top, size] = thin ? [14, 3, 8] : [20, 4, 12];
        const radius = Math.min(4, size / 2);
        const at = (amount) => `${round(clamp(amount / max, 1) * 100)}%`;
        const fill = (amount, part) => `<svg width="${at(amount)}" overflow="visible">
            <rect class="eng-bar__${part}" y="${top}" width="100%" height="${size}" rx="${radius}"></rect>
            <rect class="eng-bar__gap" x="100%" y="${top}" width="2" height="${size}"></rect></svg>`;
        const tick = Number.isFinite(target)
            ? `<line class="eng-bar__target" x1="${at(target)}" x2="${at(target)}" y1="0" y2="${height}"></line>` : "";
        return `<svg class="eng-bar eng-tone--${tone}" height="${height}" role="img" aria-label="${escape(label)}">
            <rect class="eng-bar__track" y="${top}" width="100%" height="${size}" rx="${radius}"></rect>
            ${Number.isFinite(ahead) && ahead > value ? fill(ahead, "ahead") : ""}${fill(value, "fill")}${tick}</svg>`;
    }

    // Month to date (fill) and forecast (lighter) against the month target (tick), with the three figures as its key.
    function monthBar(toDate, forecast, target) {
        const max = Math.max(...[toDate, forecast, target].filter(Number.isFinite));
        if (!Number.isFinite(toDate) || !(max > 0)) return "";
        const tone = grade(forecast / target, 1, productionMargin);
        const label = __("Month to date {0}, forecast {1}, target {2} BCM", [number(toDate), number(forecast), number(target)]);
        return `<div class="eng-month eng-tone--${tone}">${stats([
            stat("Month to date", number(toDate), "BCM", "sm", "key-fill"),
            stat("Month forecast", number(forecast), "BCM", "sm", "key-ahead", tone),
            stat("Month target", number(target), "BCM", "sm", "key-target"),
        ], 3)}${bar(toDate, max, { tone, ahead: forecast, target, label })}</div>`;
    }

    // Availability or utilisation against its target: the value and pp gap in its grade's colour, then a bar
    // with the target tick.
    function measure(label, value, target, key = "") {
        const tone = grade(value, target, availabilityMargin);
        const shown = percent(value);
        const gap = shown !== dash && Number.isFinite(target)
            ? `<span class="eng-measure__gap eng-text--${tone}">${t("{0} pp", [signed((value - target) * 100, 1)])}</span>` : "";
        return `<div class="eng-measure">
            <span class="eng-measure__label${key ? ` eng-swatch eng-tone--${key}` : ""}">${t(label)}</span>
            <strong class="eng-measure__value eng-text--${shown === dash ? "muted" : tone}">${escape(shown)}</strong>${gap}
            ${bar(value, 1, { tone, target, label: __("{0} {1}, target {2}", [__(label), shown, percent(target)]) })}</div>`;
    }

    function production(data) {
        const tone = grade(data.achievement / 100, 1, productionMargin);
        const achievement = Number.isFinite(data.achievement) ? `${number(data.achievement, 1)}%` : dash;
        const aside = data.date
            ? pill(date(data.date), "neutral") + (data.partial ? pill(__("Partial"), "warn") : "")
            : pill(__("No daily snapshot"), "neutral");
        return panel("Production performance", stats([
                stat("Daily actual", number(data.actual), "BCM", "lg"),
                stat("Target achievement", achievement, "", "lg", tone),
            ], 2)
            + bar(data.actual, Math.max(data.actual ?? 0, data.target ?? 0), { tone, target: data.target,
                label: __("Daily actual {0} BCM, target {1} BCM", [number(data.actual), number(data.target)]) })
            + stats([
                stat("Daily target", number(data.target), "BCM", "sm"),
                stat("Daily variance", signed(data.variance), "BCM", "sm", tone),
                stat("Average BCM/h", number(data.bcm_per_hour, 1), targetNote(data.bcm_per_hour_target, 1), "sm",
                    grade(data.bcm_per_hour / data.bcm_per_hour_target, 1, productionMargin)),
            ], 3)
            + monthBar(data.month_to_date, data.month_forecast, data.month_target),
            { aside, glyph: ["trending-up", "blue"] });
    }

    // One card per fleet group; stacked puts utilisation under availability for a narrow panel.
    function groupCards(data, stacked = false) {
        return `<div class="eng-stat-grid eng-stat-grid--3">${fleetGroups.map(([label, key]) => {
            const row = data[key] ?? {};
            return `<div class="eng-stat eng-stat--group eng-tone--${key}"><h4 class="eng-swatch">${t(label)}</h4>
                <div class="eng-stat-grid eng-stat-grid--${stacked ? 1 : 2}">
                    ${measure("Availability", row.availability, data.availability_target)}
                    ${measure("Utilisation", row.utilisation, data.utilisation_target)}</div></div>`;
        }).join("")}</div>`;
    }

    function engineering(data) {
        const machines = Number.isFinite(data.reporting_fleet)
            ? pill(__("{0} machines", [number(data.reporting_fleet)]), "neutral") : "";
        return panel("Engineering performance", groupCards(data, true),
            { aside: machines + legend(["target", "Target"]), glyph: ["wrench", "violet"] });
    }

    // Litres per BCM against the Diesel L/BCM Tracker's limits: good up to green, amber up to amber, red above.
    function dieselTone(cap, green, amber) {
        if (!Number.isFinite(cap) || !Number.isFinite(green) || !Number.isFinite(amber)) return "neutral";
        if (cap <= green) return "good";
        return cap <= amber ? "warn" : "bad";
    }

    function diesel(data) {
        const glyph = ["fuel", "blue"];
        if (!data) return panel("Diesel cap", empty("Diesel figures are unavailable."), { glyph });
        const tone = dieselTone(data.cap, data.green_limit, data.amber_limit);
        const limits = pill(__("Green ≤ {0} · amber ≤ {1} L/BCM", [number(data.green_limit, 2), number(data.amber_limit, 2)]),
            "neutral");
        return panel("Diesel cap", stats([
                stat("Diesel cap", number(data.cap, 2), "L/BCM", "lg", "tint", tone),
                stat("Diesel issued", number(data.litres), "L", "sm"),
                stat("Production", number(data.bcm), "BCM", "sm"),
            ], 3)
            + bar(data.cap, Math.max(data.cap ?? 0, data.amber_limit ?? 0), { tone, target: data.green_limit,
                label: __("Diesel cap {0} L/BCM, green limit {1}", [number(data.cap, 2), number(data.green_limit, 2)]) }),
            { aside: limits + legend(["target", "Green limit"]), glyph });
    }

    function overview(data) {
        const safety = data.safety ?? {};
        const ltifrTone = safety.ltifr <= safety.ltifr_target ? "good" : "bad";
        const ltifrNote = targetNote(safety.ltifr_target, 2) + (safety.ltifr_scope === "company" ? ` · ${__("company")}` : "");
        const announcement = data.announcement_title || data.announcement_message
            ? `<h4>${escape(data.announcement_title)}</h4><p class="eng-note">${escape(data.announcement_message)}</p>`
            : empty("No announcement has been posted.");
        return `${panel("Safety performance", stats([
                stat("LTI-free days", number(safety.lti_free_days), "", "lg", "tint", "good"),
                stat("Scratch-free days", number(safety.scratch_free_days), "", "lg", "tint", "good"),
                stat("LTIFR", number(safety.ltifr, 2), ltifrNote, "lg", "tint", ltifrTone),
                stat("Incidents in period", number(safety.incidents), "", "lg", "tint", safety.incidents > 0 ? "bad" : "good"),
            ], 4), { glyph: ["shield-check", "green"] })}
            <div class="eng-row">${production(data.production ?? {})}${engineering(data.engineering ?? {})}</div>
            <div class="eng-row eng-row--2-1">${diesel(data.diesel)}
                ${panel("Employee announcements", announcement, { mod: "accent", glyph: ["megaphone", "gray"] })}</div>`;
    }

    // Columns of daily actual BCM in their grade's colour (lighter when partial), a target tick across each day.
    function productionTrend(days, title = "Production trend") {
        const glyph = ["chart-column", "blue"];
        if (!days.length) {
            return panel(title, empty("No daily production snapshots are available for this period."), { glyph });
        }
        const maximum = Math.max(1, ...days.flatMap(({ actual, target }) => [actual ?? 0, target ?? 0]));
        const top = (value) => round(100 - (clamp(value, maximum) / maximum) * 92);
        const slot = 100 / days.length;
        const marks = days.map(({ actual, target, partial }, index) => {
            const x = index * slot;
            const column = Number.isFinite(actual) && actual > 0
                ? `<svg class="eng-column eng-tone--${grade(actual / target, 1, productionMargin)}${partial ? " eng-column--partial" : ""}"
                    x="${round(x + slot * 0.2)}%" y="${top(actual)}%" width="${round(slot * 0.6)}%" height="${round(100 - top(actual))}%">
                    <rect width="100%" height="100%" rx="4"></rect><rect y="50%" width="100%" height="50%"></rect></svg>` : "";
            const tick = Number.isFinite(target) ? `<line class="eng-column-chart__target" x1="${round(x + slot * 0.1)}%"
                x2="${round(x + slot * 0.9)}%" y1="${top(target)}%" y2="${top(target)}%"></line>` : "";
            return column + tick;
        });
        const labels = days.map(({ date: day, actual, target, partial }) => {
            const tip = __("{0}. Actual {1} BCM. Target {2} BCM.", [date(day), number(actual), number(target)])
                + (partial ? ` ${__("Partial snapshot.")}` : "");
            return `<li title="${escape(tip)}" aria-label="${escape(tip)}">
                <span class="eng-columns__value">${escape(Number.isFinite(actual) ? compact.format(actual) : dash)}</span>
                <time datetime="${escape(day)}">${escape(shortDate.format(new Date(`${day}T00:00:00Z`)))}</time>
            </li>`;
        });
        const keys = [["target", "Target"], ["good", "≥ target"], ["warn", "≥ 90%"], ["bad", "< 90%"]];
        if (days.some(({ partial }) => partial)) keys.push(["partial", "Partial"]);
        return panel(title, `<div class="eng-column-chart" aria-hidden="true"><svg>${marks.join("")}</svg></div>
            <ol class="eng-columns">${labels.join("")}</ol>`, { aside: legend(...keys), glyph });
    }

    function breakdowns(data) {
        const rows = data.top_breakdowns;
        const glyph = ["wrench", "red"];
        if (!rows?.length) {
            return panel("Breakdown drivers", empty(rows
                ? "No breakdown hours recorded in the A&U calculation."
                : "Breakdown hours are unavailable for this period."), { glyph });
        }
        const items = rows.map(({ fleet, category, hours }) => `<li>
            <div class="eng-rank-list__item"><span><strong>${escape(fleet)}</strong> ${tag(category)}</span>
                <strong>${t("{0} h", [number(hours)])}</strong></div>
            ${bar(hours, rows[0].hours, { tone: groupOf(category), label: __("{0}: {1} breakdown hours", [fleet, number(hours)]) })}
        </li>`);
        return panel("Breakdown drivers", `<ol class="eng-rank-list">${items.join("")}</ol>`,
            { aside: pill(__("Breakdown hours"), "neutral"), glyph });
    }

    function availabilityGaps(target, measured, data) {
        const glyph = ["target", "violet"];
        if (!measured.length || !Number.isFinite(target)) {
            return panel("Availability vs target", empty("No availability comparisons are available for this period."), { glyph });
        }
        const rows = [...measured].sort(([, a], [, b]) => data[a].availability - data[b].availability);
        const cards = rows.map(([label, key]) => {
            const tone = grade(data[key].availability, target, availabilityMargin);
            return `<div class="eng-stat eng-stat--tint eng-stat--${tone}">${measure(label, data[key].availability, target, key)}</div>`;
        });
        return panel("Availability vs target", `<div class="eng-stat-grid eng-stat-grid--3">${cards.join("")}</div>`,
            { aside: legend(["target", "Target"]), glyph });
    }

    function briefing(data) {
        const production = data.production ?? {};
        const engineering = data.engineering ?? {};
        const target = engineering.availability_target;
        const measured = fleetGroups.filter(([, key]) => Number.isFinite(engineering[key]?.availability));
        const below = Number.isFinite(target) ? measured.filter(([, key]) => engineering[key].availability < target) : [];
        const belowNames = !measured.length || !Number.isFinite(target) ? dash
            : below.length ? below.map(([label]) => __(label)).join(" · ") : __("None");
        const breakdown = engineering.top_breakdowns?.[0];
        const gapTone = production.variance < 0 ? grade(production.achievement / 100, 1, productionMargin) : "good";
        return `${stats([
                stat(production.partial ? "Daily BCM gap · partial" : "Daily BCM gap", signed(production.variance), "BCM",
                    "lg", "tint", gapTone),
                stat("Below availability target", belowNames, "", "lg", "tint", below.length ? "bad" : "good"),
                stat("Top breakdown driver", breakdown?.fleet ?? dash, breakdown ? __("{0} h", [number(breakdown.hours)]) : "",
                    "lg", "tint", "bad"),
            ], 3)}
            <div class="eng-row eng-row--3-2">${productionTrend((data.production_trend ?? []).slice(-7))}${breakdowns(engineering)}</div>
            ${availabilityGaps(target, measured, engineering)}`;
    }

    const durationLabel = (hours) => hours < 48 ? __("{0} h", [number(hours)]) : __("{0} d", [number(hours / 24)]);

    // One line per machine: machine and category, then what the list measures, then a note or chips.
    // Both lists use the same three columns, so side by side they line up row for row.
    function rankRow(machine, category, measure, detail) {
        return `<li class="eng-line-row"><span class="eng-line-row__machine"><strong>${escape(machine)}</strong>
            ${tag(category)}</span>${measure}${detail}</li>`;
    }

    const firstLine = (text) => text?.trim() ? text.trim().split("\n")[0] : dash;
    const lineNote = (text) => `<span class="eng-note eng-note--line" title="${escape(text)}">${escape(text)}</span>`;

    // Time down as a bar (its colour is the 24 h / 72 h grade) with the time at its end.
    function machinesDown(down) {
        const glyph = ["clock", "red"];
        if (!down) return panel("Machines down now", empty("Breakdown records are unavailable."), { glyph });
        if (!down.count) return panel("Machines down now", empty("No open breakdowns."), { glyph });
        const longest = down.machines[0]?.hours;
        const items = down.machines.map(({ machine, category, reason, hours, indicator }) => rankRow(machine, category,
            `<span class="eng-line-row__measure">${bar(hours, longest, { tone: downTone[indicator], thin: true,
                label: durationLabel(hours) })}<strong>${escape(durationLabel(hours))}</strong></span>`,
            lineNote(firstLine(reason))));
        const more = down.count - down.machines.length;
        const aside = pill(__("{0} open", [down.count]), "neutral")
            + pill(__("{0} ≥ {1} h", [down.red, down.red_hours]), down.red ? "bad" : "neutral")
            + (more > 0 ? pill(__("+{0} not shown", [more]), "neutral") : "");
        return panel("Machines down now", `<ol class="eng-rank-list eng-rank-list--down">${items.join("")}</ol>`, { aside, glyph });
    }

    // The top finding as a chip (full text in the tooltip), then "+n" for the rest. The report already
    // cuts the list with a last "+n more", which is added to the count.
    function findingChips(findings) {
        const parts = (findings ?? "").split(" · ").map((part) => part.trim()).filter(Boolean);
        if (!parts.length) return lineNote(dash);
        const cut = parts.at(-1).match(/^\+(\d+)/);
        const named = cut ? parts.slice(0, -1) : parts;
        const hidden = named.length - findingChipCount + (cut ? Number(cut[1]) : 0);
        const chips = named.slice(0, findingChipCount).map((part) => {
            const short = part.length > findingLength ? `${part.slice(0, findingLength - 1).trimEnd()}…` : part;
            return `<span class="eng-chip" title="${escape(part)}">${escape(short)}</span>`;
        });
        if (hidden > 0) chips.push(`<span class="eng-chip eng-chip--more">${t("+{0}", [hidden])}</span>`);
        return `<span class="eng-chips">${chips.join("")}</span>`;
    }

    function topRisk(risk) {
        const glyph = ["triangle-alert", "amber"];
        if (!risk) return panel("Top risk machines", empty("Site Condition Monitoring is unavailable."), { glyph });
        if (!risk.machines.length) return panel("Top risk machines", empty("No machines at high or critical risk."), { glyph });
        const items = risk.machines.map(({ machine, category, risk: level, findings }) => rankRow(machine, category,
            `<span class="eng-line-row__measure">${frappe.ui.badge.html({ label: __(level), theme: riskTheme[level] || "gray" })}</span>`,
            findingChips(findings)));
        const aside = pill(__("{0} critical", [risk.critical]), risk.critical ? "bad" : "neutral")
            + pill(__("{0} high", [risk.high]), risk.high ? "warn" : "neutral");
        return panel("Top risk machines", `<ol class="eng-rank-list eng-rank-list--risk">${items.join("")}</ol>`, { aside, glyph });
    }

    // Needed per day against the daily target: at or under it is good, up to the margin over it amber.
    function neededTone(needed, daily) {
        if (!Number.isFinite(needed) || !Number.isFinite(daily)) return "neutral";
        return needed <= daily ? "good" : grade(daily / needed, 1, productionMargin);
    }

    function monthOutlook(outlook) {
        const glyph = ["calendar-days", "blue"];
        if (!outlook?.date) return panel("Month outlook", empty("No month-to-date production is available."), { glyph });
        return panel("Month outlook", `<div class="eng-row eng-row--2-1">
            ${monthBar(outlook.month_to_date, outlook.forecast, outlook.month_target)}
            ${stats([
                stat("Days left", number(outlook.days_left), "", "tint", "info"),
                stat("Needed per day", number(outlook.needed_per_day), "BCM", "tint",
                    neededTone(outlook.needed_per_day, outlook.daily_target)),
            ], 2)}</div>`, { aside: pill(date(outlook.date), "neutral") + legend(["target", "Target"]), glyph });
    }

    function fleetStatus(data) {
        return `${panel("Availability and utilisation", groupCards(data.engineering ?? {}),
                { aside: legend(["target", "Target"]), glyph: ["gauge", "violet"] })}
            <div class="eng-row">${machinesDown(data.machines_down)}${topRisk(data.top_risk)}</div>
            ${monthOutlook(data.month_outlook)}`;
    }

    // A top of scale for a measure in hours or BCM: the first of 1, 2, 3, 4, 5, 6, 8 or 10 times a power of ten at or
    // above the maximum, so the half-way line is a round number too.
    function niceMax(values) {
        const maximum = Math.max(0, ...values.filter(Number.isFinite));
        if (!(maximum > 0)) return 0;
        const power = 10 ** Math.floor(Math.log10(maximum));
        return [1, 2, 3, 4, 5, 6, 8, 10].map((step) => step * power).find((step) => step >= maximum);
    }

    // Lines per day on a 0 to max scale. The viewBox stretches to the box and the strokes keep their width.
    // A missing figure breaks the line; a series marked target is drawn as the dashed target line. Each day has a
    // hover area whose title lists every series that day.
    function lineChart(days, series, { max, format, label }) {
        if (!days.length || !(max > 0)) return empty("No daily figures are available for this period.");
        const x = (index) => days.length > 1 ? round((index / (days.length - 1)) * 100) : 50;
        const y = (value) => round(100 - clamp(value / max, 1) * 100);
        const paths = series.map(({ key, target, values }) => {
            const runs = [[]];
            values.forEach((value, index) => Number.isFinite(value)
                ? runs.at(-1).push(`${x(index)},${y(value)}`) : runs.push([]));
            const kind = target ? "eng-line-chart__target" : `eng-line eng-tone--${key}`;
            return runs.filter((run) => run.length).map((run) => `<polyline class="${kind}"
                points="${run.length > 1 ? run.join(" ") : `${run[0]} ${run[0]}`}" vector-effect="non-scaling-stroke"></polyline>`).join("");
        });
        const width = days.length > 1 ? 100 / (days.length - 1) : 100;
        const hits = days.map((day, index) => {
            const tip = [date(day), ...series.map(({ label: name, values }) => `${__(name)}: ${format(values[index])}`)].join("\n");
            return `<rect class="eng-line-chart__hit" x="${round(x(index) - width / 2)}" y="0" width="${round(width)}" height="100">
                <title>${escape(tip)}</title></rect>`;
        });
        const latest = (values) => values.findLast(Number.isFinite);
        const keys = series.map(({ key, target, label: name, values }) => `<span class="eng-legend__item ${target
            ? "eng-legend__item--target" : `eng-tone--${key}`}">${t(name)} <strong>${escape(format(latest(values)))}</strong></span>`);
        return `<div class="eng-line-chart">
                <ol class="eng-line-chart__axis" aria-hidden="true"><li>${escape(format(max))}</li><li>${escape(format(max / 2))}</li><li>${escape(format(0))}</li></ol>
                <svg viewBox="0 0 100 100" preserveAspectRatio="none" role="img" aria-label="${escape(label)}">${paths.join("")}${hits.join("")}</svg>
                <div class="eng-line-chart__dates"><time>${escape(date(days[0]))}</time><time>${escape(date(days.at(-1)))}</time></div>
            </div><span class="eng-legend">${keys.join("")}</span>`;
    }

    // One line per fleet group for a measure of the engine's day rows, on the days any group has a figure.
    function fleetChart(title, glyph, daily, field, { max, target, format }) {
        const days = [...new Set(fleetGroups.flatMap(([, key]) => (daily[key] ?? []).map((row) => row.date)))].sort();
        const series = fleetGroups.filter(([, key]) => daily[key]?.length).map(([name, key]) => {
            const byDay = new Map(daily[key].map((row) => [row.date, row[field]]));
            return { key, label: name, values: days.map((day) => byDay.get(day)) };
        });
        const measured = series.length;
        if (Number.isFinite(target)) series.push({ target: true, label: "Target", values: days.map(() => target) });
        const scale = max ?? niceMax(series.flatMap(({ values }) => values));
        return panel(title, measured ? lineChart(days, series, { max: scale, format, label: __(title) })
            : empty("No daily figures are available for this period."), { glyph });
    }

    // Month to date against the daily targets added up (the last known target carries over a day without one).
    function monthToDate(days) {
        const glyph = ["trending-up", "blue"];
        let total = 0;
        let daily;
        const target = days.map((day) => {
            daily = Number.isFinite(day.target) ? day.target : daily;
            total += daily ?? 0;
            return Number.isFinite(daily) ? total : null;
        });
        const series = [
            { key: "info", label: "Month to date", values: days.map((day) => day.to_date) },
            { target: true, label: "Target to date", values: target },
        ];
        const format = (value) => Number.isFinite(value) ? __("{0} BCM", [compact.format(value)]) : dash;
        return panel("Month to date", lineChart(days.map((day) => day.date), series,
            { max: niceMax(series.flatMap(({ values }) => values)), format, label: __("Month to date against target") }), { glyph });
    }

    function trends(data) {
        const days = data.production_trend ?? [];
        const engineering = data.engineering ?? {};
        const daily = engineering.fleet_days ?? {};
        const hours = (value) => Number.isFinite(value) ? __("{0} h", [number(value)]) : dash;
        return `${productionTrend(days, "Production per day")}
            <div class="eng-row eng-row--4">${monthToDate(days)}
                ${fleetChart("Availability", ["gauge", "violet"], daily, "availability",
                    { max: 1, target: engineering.availability_target, format: percent })}
                ${fleetChart("Utilisation", ["gauge", "violet"], daily, "utilisation",
                    { max: 1, target: engineering.utilisation_target, format: percent })}
                ${fleetChart("Breakdown hours", ["wrench", "red"], daily, "breakdown_hours", { format: hours })}</div>`;
    }

    // For the bench-free test (tests/test_site_dashboard.cjs).
    frappe.pages[route].markup = { overview, briefing, fleetStatus, trends };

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
                    ${t("{0} to {1}", [date(data.from_date), date(data.to_date)])}
                    ${data.through_date ? `<span>· ${t("Data through {0}", [date(data.through_date)])}</span>` : ""}` : "";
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
                <section class="eng-stack" data-slide hidden>${briefing(data)}</section>
                <section class="eng-stack" data-slide hidden>${fleetStatus(data)}</section>
                <section class="eng-stack" data-slide hidden>${trends(data)}</section>`;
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
