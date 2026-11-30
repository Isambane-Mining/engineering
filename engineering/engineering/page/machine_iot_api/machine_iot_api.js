frappe.pages["machine-iot-api"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: "Machine IoT API Engine",
        single_column: true
    });

    const $body = $(page.body);
    let oem = "BELL";
    let dataset = "fleet";
    let start = 0;
    let selected = null;
    let requestToken = 0;
    let refreshTimer;
    const filters = {date_from: "", date_to: "", site: "", shift: "", import_status: "", fleet_number: ""};
    const filterControls = {};
    const pageLength = 25;

    const OEMS = ["BELL", "KOBELCO", "MPI", "CTRACK", "CAT", "VOLVO"];
    let catalogue = {};

    const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;",
        '"': "&quot;", "'": "&#39;"
    })[c]);

    const display = value => {
        if (value === null || value === undefined || value === "") return "—";
        if (typeof value === "object") return JSON.stringify(value);
        return String(value);
    };

    function renderShell() {
        $body.html(`
<div class="mio-shell">
                <div class="mio-heading">
                    <div>
                        <h2>Machine IoT API Engine</h2>
                        <div class="mio-muted">OEM API results · Inspect, search and explore source data</div>
                    </div>
                    <span class="mio-status">Read-only data browser</span>
                </div>

                <div class="mio-filter-bar" aria-label="Global report filters">
                    <div id="mio-filter-controls" class="mio-filter-controls"></div>
                    <div class="mio-filter-actions">
                        <button class="btn btn-primary btn-sm" id="mio-refresh">Refresh</button>
                        <button class="btn btn-default btn-sm" id="mio-clear-filters">Clear</button>
                        <button class="btn btn-default btn-sm" id="mio-export">Export Excel</button>
                    </div>
                </div>
                <div class="mio-tabs" id="mio-oems">
                    ${OEMS.map(name => `
                        <button class="mio-tab ${name === oem ? "active" : ""}" data-oem="${name}">${name}</button>
                    `).join("")}
                </div>

                <div class="mio-summary" id="mio-summary" aria-live="polite"></div>

                <div class="mio-meta">
                    <div>
                        <strong id="mio-oem-title">BELL</strong>
                        <div class="mio-muted" id="mio-dataset-title">Fleet / Machines</div>
                    </div>
                    <div class="mio-status" id="mio-count">Loading...</div>
                </div>

                <div class="mio-layout">
                    <section class="mio-panel">
                        <div class="mio-panel-title">Datasets</div>
                        <div id="mio-datasets"></div>
                    </section>

                    <section class="mio-panel">
                        <div class="mio-panel-title mio-results-heading">
                            <span id="mio-table-title">API Results</span>
                            <div id="mio-hours-legend" class="mio-hours-legend" hidden>
                                <strong>Legend:</strong>
                                <span class="mio-legend-item">
                                    <span class="mio-legend-dot mio-day-dot"></span>
                                    End of Day Shift Machine Hours
                                </span>
                                <span class="mio-legend-item">
                                    <span class="mio-legend-dot mio-night-dot"></span>
                                    End of Night Shift Machine Hours
                                </span>
                                <span class="mio-legend-item">
                                    <span class="mio-shift-badge mio-shift-missing">Missing</span>
                                    Missing
                                </span>
                                <span class="mio-legend-item">
                                    <span class="mio-shift-badge mio-shift-failed">Failed</span>
                                    Failed
                                </span>
                            </div>
                        </div>
                        <div class="mio-content">
                            <div class="mio-muted mio-note" id="mio-note" hidden></div>
                            <div class="mio-table-wrap" id="mio-table">
                                <div class="mio-empty">Loading records...</div>
                            </div>
                        </div>
                        <div class="mio-pagination">
                            <span class="mio-muted" id="mio-page-label">Page 1</span>
                            <div class="mio-pagination-actions">
                                <button class="btn btn-default btn-sm" id="mio-prev">Previous</button>
                                <button class="btn btn-default btn-sm" id="mio-next">Next</button>
                            </div>
                        </div>
                    </section>

                    <section class="mio-panel mio-right">
                        <div class="mio-panel-title">Record details</div>
                        <div id="mio-details" class="mio-details">
                            <div class="mio-empty">Select a record to inspect its fields and source data.</div>
                        </div>
                    </section>
                </div>
            </div>
        `);

        renderMetrics({summary: {}, comparison: []});
        initReportFilters();
        bindEvents();
        $("#mio-datasets").html(
            '<div class="mio-empty">Loading datasets...</div>'
        );

        frappe.call({
            method: "engineering.controllers.machine_iot_api_engine.get_catalogue",
            callback: function(r) {
                if (r.exc || !r.message) {
                    $("#mio-datasets").html(
                        '<div class="mio-empty">Could not load OEM datasets.</div>'
                    );
                    return;
                }

                catalogue = r.message;
                renderDatasets();
                loadData();
            }
        });
    }

    function renderDatasets() {
        const items = (catalogue[oem] || []).map(
            item => [item.key, item.label]
        );
        if (!items.some(item => item[0] === dataset)) {
            dataset = items.length ? items[0][0] : "";
        }

        $("#mio-datasets").html(items.length
            ? items.map(([key, label]) => `
                <button class="mio-dataset ${dataset === key ? "active" : ""}" data-dataset="${key}">
                    ${esc(label)}
                </button>
            `).join("")
            : `<div class="mio-empty">No verified dataset available for ${esc(oem)} yet.</div>`
        );

        $("#mio-note").text("").prop("hidden", true);
        $("#mio-oem-title").text(oem);
        $("#mio-dataset-title").text(items.find(x => x[0] === dataset)?.[1] || "No dataset");
        $("#mio-count").text(items.length ? "Existing stored API records" : "Integration not yet available");
        $("#mio-table").html(`<div class="mio-empty">${items.length ? "Select a dataset." : "No stored data configured for this OEM."}</div>`);
        $("#mio-details").html(`<div class="mio-empty">Select a record to inspect its details.</div>`);
    }

    function loadData() {
        const token = ++requestToken;
        $("#mio-export").prop("disabled", !dataset);
        if (!dataset) {
            renderMetrics({summary: {machines_reporting: 0, failed_imports: 0, stale_measurements: 0}, comparison: []});
            $("#mio-prev, #mio-next").prop("disabled", true);
            $("#mio-page-label").text("No records");
            return;
        }
        $("#mio-details").html('<div class="mio-empty">Select a record to inspect its details.</div>');
        $("#mio-table").html(`<div class="mio-empty">Loading API records...</div>`);

        frappe.call({
            method: "engineering.controllers.machine_iot_api_engine.get_dataset",
            args: {oem, dataset, filters: {...filters}, start, page_length: pageLength},
            callback: function(r) {
                if (token !== requestToken) return;
                if (r.exc || !r.message) {
                    renderMetrics({summary: {}, comparison: []});
                    $("#mio-table").html(`<div class="mio-empty">Unable to load records. Check permissions and server logs.</div>`);
                    return;
                }
                renderTable(r.message);
            },
            error: function() {
                if (token !== requestToken) return;
                renderMetrics({summary: {}, comparison: []});
                $("#mio-table").html(`<div class="mio-empty">Request failed. Check your access permissions.</div>`);
            }
        });
    }

    function renderTable(data) {
        renderMetrics(data);
        const fields = data.fields;
        const rows = data.rows;

        if (oem === "BELL" && dataset === "hours") {
            renderBellHoursTable(data);
            return;
        }

        $("#mio-hours-legend").prop("hidden", true);
        const showRowNumbers = true;
        const cellContent = (row, field) => {
            const value = row[field.fieldname];
            if (!showRowNumbers && ["day_hours", "night_hours"].includes(field.fieldname) &&
                ["Failed", "Missing"].includes(value)) {
                const stateClass = value === "Failed" ? "mio-shift-failed" : "mio-shift-missing";
                return `<span class="mio-shift-badge ${stateClass}">${esc(value)}</span>`;
            }
            return esc(display(value));
        };

        $("#mio-note").text(data.note || "").prop("hidden", !data.note);
        $("#mio-table-title").text(data.label + " — API Results");
        $("#mio-count").text(`${data.doctype} · ${rows.length} records shown`);
        $("#mio-page-label").text(`Showing ${start + 1}–${start + rows.length}${data.has_more ? " · More available" : ""}`);
        $("#mio-prev").prop("disabled", start === 0);
        $("#mio-next").prop("disabled", !data.has_more);

        if (!rows.length) {
            $("#mio-table").html(`<div class="mio-empty">No records found.</div>`);
            return;
        }

        $("#mio-table").html(`
            <table class="mio-table">
                <thead><tr>
                    ${showRowNumbers ? "<th>#</th>" : ""}
                    ${fields.map(f => `<th>${esc(f.label)}</th>`).join("")}
                </tr></thead>
                <tbody>
                    ${rows.map((row, index) => `
                        <tr data-name="${esc(row.name)}" class="${selected === row.name ? "selected" : ""}">
                            ${showRowNumbers ? `<td>${start + index + 1}</td>` : ""}
                            ${fields.map(f => `<td class="${f.fieldname === "data_quality" ? "mio-quality" : ""}" title="${esc(display(row[f.fieldname]))}">${cellContent(row, f)}</td>`).join("")}
                        </tr>
                    `).join("")}
                </tbody>
            </table>
        `);
    }


    function renderBellHoursTable(data) {
        const rows = [...(data.rows || [])].sort((a, b) => {
            const dateA = String(a.shift_date || "9999-99-99");
            const dateB = String(b.shift_date || "9999-99-99");

            return dateA.localeCompare(dateB) ||
                String(a.fleet_number || "").localeCompare(
                    String(b.fleet_number || ""),
                    undefined,
                    {numeric: true}
                );
        });

        start = Number(data.start ?? start);

        $("#mio-hours-legend").prop("hidden", false);
        $("#mio-note").text(data.note || "").prop("hidden", !data.note);
        $("#mio-table-title").text(data.label + " — API Results");
        $("#mio-count").text(`${data.doctype} · ${data.total} records`);

        const pageStart = Number(data.start ?? start);
        const previousStart = data.previous_start ?? 0;
        const nextStart = data.next_start ?? null;

        $("#mio-table").data("previous-start", previousStart);
        $("#mio-table").data("next-start", nextStart);

        $("#mio-page-label").text(
            rows.length
                ? `Showing ${pageStart + 1}–${pageStart + rows.length} of ${data.total}`
                : "No records"
        );

        $("#mio-prev").prop("disabled", !data.has_previous);
        $("#mio-next").prop("disabled", !data.has_more);

        if (!rows.length) {
            $("#mio-table").html(
                '<div class="mio-empty">No records found.</div>'
            );
            return;
        }

        const counts = new Map();

        rows.forEach(row => {
            const key = String(row.shift_date || "");
            if (!counts.has(key)) counts.set(key, new Set());
            counts.get(key).add(row.fleet_number || row.name);
        });

        const formatDate = value => {
            const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);

            if (!match) return "Unclassified date";

            const [, year, month, day] = match;

            return new Date(
                Number(year),
                Number(month) - 1,
                Number(day)
            ).toLocaleDateString("en-ZA", {
                day: "numeric",
                month: "long",
                year: "numeric"
            });
        };

        const shiftCell = (label, value, shift) => {
            let valueMarkup;

            if (value === "Failed" || value === "Missing" ||
                value === null || value === undefined || value === "") {

                const status = value === "Failed" ? "Failed" : "Missing";
                const stateClass = status === "Failed"
                    ? "mio-shift-failed"
                    : "mio-shift-missing";

                valueMarkup =
                    `<span class="mio-shift-badge ${stateClass}">${status}</span>`;
            } else {
                const numeric = Number(value);
                const formatted = Number.isFinite(numeric)
                    ? numeric.toFixed(2)
                    : display(value);

                valueMarkup =
                    `<span class="mio-shift-value mio-${shift}-value">${esc(formatted)}</span>`;
            }

            return `
                <span class="mio-shift-entry">
                    <span class="mio-shift-name mio-${shift}-name">${label}</span>
                    ${valueMarkup}
                </span>
            `;
        };

        let currentDate = null;
        const body = [];

        rows.forEach(row => {
            const date = String(row.shift_date || "");

            if (date !== currentDate) {
                currentDate = date;

                const count = counts.get(date)?.size || 0;

                body.push(`
                    <tr class="mio-date-group">
                        <td colspan="4">
                            <span class="mio-date-chevron">⌄</span>
                            <span class="mio-date-icon">▦</span>
                            <strong>${esc(formatDate(date))}</strong>
                            <span class="mio-group-count">
                                ${count} ${count === 1 ? "machine" : "machines"}
                            </span>
                        </td>
                    </tr>
                `);
            }

            const total = row.total_hours;
            const totalDisplay = total === null || total === undefined
                ? "—"
                : Number.isFinite(Number(total))
                    ? Number(total).toFixed(2)
                    : display(total);

            body.push(`
                <tr data-name="${esc(row.name)}"
                    class="${selected === row.name ? "selected" : ""}">
                    <td>${esc(date)}</td>
                    <td>${esc(row.fleet_number || "Unmapped")}</td>
                    <td>
                        <div class="mio-shift-values">
                            ${shiftCell("Day", row.day_hours, "day")}
                            ${shiftCell("Night", row.night_hours, "night")}
                        </div>
                    </td>
                    <td class="mio-total-hours">${esc(totalDisplay)}</td>
                </tr>
            `);
        });

        $("#mio-table").html(`
            <table class="mio-table mio-bell-hours-table">
                <thead>
                    <tr>
                        <th>Date</th>
                        <th>Fleet Number</th>
                        <th>Shift Machine Hours</th>
                        <th>Total Machine Hours</th>
                    </tr>
                </thead>
                <tbody>${body.join("")}</tbody>
            </table>
        `);
    }

    function renderMetrics(data) {
        const summary = data.summary || {};
        const diesel = summary.diesel_usage;
        const dieselDisplay = diesel ? Object.entries(diesel).map(([unit, value]) => `${value} ${unit}`).join(" · ") : null;
        const cards = [
            ["Machines Reporting", summary.machines_reporting],
            [oem === "BELL" ? "Total Machine Hours" : "Total Working Hours", summary.total_hours],
            [oem === "BELL" ? "Day Shift Machine Hours" : "Day Shift Working Hours", summary.day_hours],
            [oem === "BELL" ? "Night Shift Machine Hours" : "Night Shift Working Hours", summary.night_hours],
            ["24-Hour Diesel Usage", dieselDisplay],
            ["Failed Imports", summary.failed_imports],
            ["Stale Measurements", summary.stale_measurements]
        ];
        $("#mio-summary").html(cards.map(([label, value]) => `<div class="mio-card"><div class="mio-muted">${esc(label)}</div><strong>${esc(display(value))}</strong></div>`).join(""));
    }



    function initReportFilters() {
        const definitions = [
            {fieldname: "site", label: "Site", fieldtype: "Link", options: "Location"},
            {fieldname: "date_from", label: "From Date", fieldtype: "Date"},
            {fieldname: "date_to", label: "To Date", fieldtype: "Date"},
            {fieldname: "shift", label: "Shift", fieldtype: "Select", options: "All\nDay\nNight", default: "All"},
            {fieldname: "import_status", label: "Import Status", fieldtype: "Select", options: "All\nSuccess\nFailed\nStale", default: "All"},
            {fieldname: "fleet_number", label: "Fleet Number", fieldtype: "Data"}
        ];

        frappe.model.with_doctype("Bell Operating Hours Reading", () => {
            const $container = $("#mio-filter-controls").empty();

            definitions.forEach(definition => {
                const name = definition.fieldname;
                const $parent = $('<div class="mio-filter-control"></div>').appendTo($container);

                const df = {
                    ...definition,
                    onchange: () => {
                        const control = filterControls[name];
                        if (control) {
                            filters[name] = control.get_value() || "";
                        }
                    }
                };

                const control = frappe.ui.form.make_control({
                    parent: $parent,
                    df,
                    render_input: true
                });

                filterControls[name] = control;
                control.refresh();
                control.set_value(filters[name] || definition.default || "");

                if (name === "fleet_number") {
                    control.$input?.attr("placeholder", "Search machine...");
                }
            });
        });
    }

    function readFilterControls() {
        Object.keys(filterControls).forEach(name => {
            filters[name] = filterControls[name].get_value() || "";
        });

        if (filters.shift === "All") filters.shift = "";
        if (filters.import_status === "All") filters.import_status = "";

        return filters;
    }

    function applyFilters() {
        readFilterControls();

        if (filters.date_from && filters.date_to &&
            filters.date_from > filters.date_to) {
            frappe.msgprint({
                title: "Invalid Date Range",
                message: "From Date cannot be later than To Date.",
                indicator: "red"
            });
            return;
        }

        start = 0;
        selected = null;
        loadData();
    }

    function loadRecord(name) {
        selected = name;
        const token = requestToken;
        $("#mio-details").html(`<div class="mio-empty">Loading record...</div>`);

        frappe.call({
            method: "engineering.controllers.machine_iot_api_engine.get_record",
            args: {oem, dataset, name, filters: {...filters}},
            callback: function(r) {
                if (token !== requestToken || selected !== name) return;
                if (r.exc || !r.message) {
                    $("#mio-details").html(`<div class="mio-empty">Record could not be loaded.</div>`);
                    return;
                }
                renderRecord(r.message);
                $("#mio-table tr[data-name]").removeClass("selected");
                $("#mio-table tr[data-name]").filter(function() {
                    return $(this).attr("data-name") === name;
                }).addClass("selected");
            },
            error: function() {
                if (token !== requestToken || selected !== name) return;
                $("#mio-details").html(`<div class="mio-empty">Access denied or record unavailable.</div>`);
            }
        });
    }

    function renderRecord(data) {
        const record = data.record;
        const raw = data.raw || {};
        const fields = Object.entries(record).filter(([key, value]) =>
            key !== "name" && value !== null && value !== undefined && value !== ""
        );

        $("#mio-details").html(`
            <div class="mio-muted mio-detail-doctype">${esc(data.doctype)}</div>
            <strong>${esc(record.fleet_number || "Unmapped")}</strong>
            <dl class="mio-detail-fields">
                ${fields.map(([key, value]) => `
                    <div>
                        <dt>${esc(key.replaceAll("_", " "))}</dt>
                        <dd>${esc(display(value))}</dd>
                    </div>
                `).join("")}
            </dl>
            <div class="mio-raw">
                <div class="mio-raw-heading">
                    <strong>Original API response</strong>
                    ${Object.values(raw).some(Boolean) ? `<button class="btn btn-default btn-xs" id="mio-copy-raw">Copy</button>` : ""}
                </div>
                ${Object.entries(raw).map(([key, value]) => `
                    <div class="mio-raw-field">
                        <div class="mio-muted">${esc(key)}</div>
                        <pre>${esc(value || "No source payload stored.")}</pre>
                    </div>
                `).join("")}
                ${!Object.values(raw).some(Boolean)
                    ? `<div class="mio-empty">No original API response is stored for this record. Displayed fields are the existing processed ERPNext data.</div>`
                    : ""}
            </div>
        `);

        $("#mio-copy-raw").off("click").on("click", function() {
            const content = JSON.stringify(raw, null, 2);
            if (navigator.clipboard?.writeText) {
                navigator.clipboard.writeText(content)
                    .then(() => frappe.show_alert("Source data copied"))
                    .catch(() => frappe.msgprint("Unable to copy source data."));
            } else {
                frappe.utils.copy_to_clipboard(content);
            }
        });
    }

    function bindEvents() {
        $body.on("click", ".mio-tab", function() {
            oem = $(this).data("oem");
            dataset = "";
            start = 0;
            selected = null;
            $body.find(".mio-tab").removeClass("active");
            $(this).addClass("active");
            renderDatasets();
            loadData();
        });

        $body.on("click", ".mio-dataset", function() {
            dataset = $(this).data("dataset");
            start = 0;
            selected = null;
            renderDatasets();
            loadData();
        });

        $body.on("click", "#mio-refresh", applyFilters);

        $body.on("click", "#mio-clear-filters", function() {
            Object.entries(filterControls).forEach(([name, control]) => {
                const value = ["shift", "import_status"].includes(name) ? "All" : "";
                control.set_value(value);
            });
            applyFilters();
        });

        $body.on("keydown", "#mio-filter-controls input", function(e) {
            if (e.key === "Enter") applyFilters();
        });

        $body.on("click", "#mio-export", function() {
            readFilterControls();
            if (!dataset) return;
            const args = new URLSearchParams({oem, dataset, filters: JSON.stringify(filters)});
            window.open("/api/method/engineering.controllers.machine_iot_api_engine.export_excel?" + args.toString(), "_blank", "noopener");
        });

        $body.on("click", "#mio-prev", function() {
            const target = $("#mio-table").data("previous-start");
            start = target === undefined ? Math.max(0, start - pageLength) : Number(target);
            loadData();
        });

        $body.on("click", "#mio-next", function() {
            const target = $("#mio-table").data("next-start");
            start = target === undefined || target === null
                ? start + pageLength
                : Number(target);
            loadData();
        });

        $body.on("click", "#mio-table tr[data-name]", function() {
            loadRecord($(this).attr("data-name"));
        });
    }

    renderShell();
};
