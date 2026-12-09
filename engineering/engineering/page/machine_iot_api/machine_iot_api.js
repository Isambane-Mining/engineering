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
    const today = frappe.datetime.get_today();
    const siteStorageKey = `machine-iot-api:site:${frappe.session.user}`;
    let savedSite = [];
    try {
        const storedSite = window.localStorage.getItem(siteStorageKey) || "";
        try {
            savedSite = JSON.parse(storedSite || "[]");
        } catch {
            savedSite = storedSite ? [storedSite] : [];
        }
        if (!Array.isArray(savedSite)) savedSite = savedSite ? [String(savedSite)] : [];
    } catch {
        // The filter still works when browser storage is unavailable.
    }
    const filters = {
        date_from: `${today.slice(0, 7)}-01`,
        date_to: today,
        site: savedSite,
        shift: "",
        import_status: "",
        fleet_number: ""
    };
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
                <div class="mio-tabs" id="mio-oems">
                    ${OEMS.map(name => `
                        <button class="mio-tab ${name === oem ? "active" : ""}" data-oem="${name}">${name}</button>
                    `).join("")}
                </div>
                <div class="mio-filter-bar" aria-label="Global report filters">
                    <div id="mio-filter-controls" class="mio-filter-controls"></div>
                    <div class="mio-filter-actions">
                        <button class="btn btn-default btn-sm" id="mio-export">Export Excel</button>
                    </div>
                </div>

                <div class="mio-summary" id="mio-summary" aria-live="polite"></div>

                <div class="mio-layout">
                    <section class="mio-panel">
                        <div class="mio-panel-title">Datasets</div>
                        <div id="mio-datasets"></div>
                    </section>

                    <section class="mio-panel">
                        <div class="mio-panel-title mio-results-heading">
                            <span id="mio-fleet-totals" aria-live="polite" style="display:flex;gap:16px;flex-wrap:wrap"></span>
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
                            <span class="mio-status" id="mio-count" style="display:none"></span>
                        </div>
                        <div class="mio-content">
                            <div class="mio-muted mio-note" id="mio-note" hidden></div>
                            <div class="mio-table-wrap" id="mio-table">
                                <div class="mio-empty">Loading records...</div>
                            </div>
                        </div>
                    </section>

                    <section class="mio-panel mio-right" id="mio-details-panel" hidden>
                        <div class="mio-panel-title" style="display:flex;align-items:center;justify-content:space-between">
                            <span>Record details</span>
                            <button type="button" class="btn btn-default btn-xs" id="mio-close-details" aria-label="Close record details" title="Close">&times;</button>
                        </div>
                        <div id="mio-details" class="mio-details">
                            <div class="mio-empty">Select a record to inspect its fields and source data.</div>
                        </div>
                    </section>
                </div>
            </div>
        `);

        $("#mio-summary, #mio-count").hide();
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
        const bellOrder = {
            fleet: 0,
            hours: 1,
            fuel: 2,
            location: 7,
            faults: 8,
            loads: 4,
            payload: 3,
            idle: 5,
            levels: 6
        };
        const order = oem === "KOBELCO" ? {...bellOrder, loads: bellOrder.payload} : bellOrder;
        const items = (catalogue[oem] || [])
            .filter(item => (oem !== "BELL" || !["source", "fuel_events", "regeneration"].includes(item.key)) &&
                (oem !== "KOBELCO" || item.key !== "source"))
            .sort((a, b) => ["BELL", "KOBELCO"].includes(oem)
                ? (order[a.key] ?? 99) - (order[b.key] ?? 99) : 0)
            .map(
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

        if (oem === "BELL" && (catalogue[oem] || []).some(item => item.key === "regeneration")) {
            $("#mio-datasets").append(`
                <button type="button" class="mio-dataset" disabled aria-disabled="true"
                    style="color:var(--text-muted);background:var(--control-bg);cursor:not-allowed">
                    <span>Active Regeneration</span>
                    <small style="display:block;color:#b8860b;font-size:11px;margin-top:3px">
                        Coming soon
                    </small>
                </button>
            `);
        }

        $("#mio-note").text("").prop("hidden", true);
        $("#mio-summary, #mio-count").toggle(!["BELL", "KOBELCO", "MPI"].includes(oem));
        for (const name of ["shift", "import_status"]) {
            filterControls[name]?.$input?.prop("disabled", oem === "MPI")
                .attr("title", oem === "MPI" ? "MPI does not supply this classification" : "");
        }
        $("#mio-count").text(items.length ? "Existing stored API records" : "Integration not yet available");
        $("#mio-table").html(`<div class="mio-empty">${items.length ? "Select a dataset." : "No stored data configured for this OEM."}</div>`);
        $("#mio-details").html(`<div class="mio-empty">Select a record to inspect its details.</div>`);
    }

    function loadData() {
        renderFleetTotals(null);
        selected = null;
        $("#mio-details-panel").prop("hidden", true);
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
            args: {oem, dataset, filters: {...filters}, show_all: 1},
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

    function renderBellLocationTree(data, view = {}) {
        $("#mio-hours-legend").prop("hidden", true);
        $("#mio-table-title").hide();
        $("#mio-note").text(data.note || "").prop("hidden", !data.note);

        const dates = new Map();
        for (const row of data.rows || []) {
            const date = String(row.operational_date || "").slice(0, 10);
            const fleet = row.fleet_number || "Unmapped";
            const machine = fleet === "Unmapped" ? row.name : fleet;
            if (!dates.has(date)) dates.set(date, new Map());
            const machines = dates.get(date);
            if (!machines.has(machine)) machines.set(machine, []);
            machines.get(machine).push(row);
        }

        const timestamp = value => {
            if (!value) return "—";
            const [date, ...time] = String(value).split(" ");
            return `${esc(date)}<br>${esc(time.join(" "))}`;
        };
        const present = value => value !== null && value !== undefined && value !== "";
        const groups = [];

        for (const date of [...dates.keys()].sort().reverse()) {
            const machines = dates.get(date);
            const dateLabel = /^\d{4}-\d{2}-\d{2}$/.test(date)
                ? new Date(...date.split("-").map((part, index) =>
                    Number(part) - (index === 1 ? 1 : 0)
                )).toLocaleDateString("en-ZA", {
                    day: "numeric", month: "long", year: "numeric"
                })
                : "Unclassified date";
            const machineGroups = [];

            for (const machine of [...machines.keys()].sort((a, b) =>
                String(a).localeCompare(String(b), undefined, {numeric: true})
            )) {
                const rows = machines.get(machine).sort((a, b) =>
                    String(b[view.sortField || "location_timestamp"] || "").localeCompare(String(a[view.sortField || "location_timestamp"] || "")) ||
                    String(b.fetched_at || "").localeCompare(String(a.fetched_at || "")) ||
                    String(a.name).localeCompare(String(b.name))
                );

                const records = rows.map(row => {
                    const gps = present(row.latitude) && present(row.longitude)
                        ? `${display(row.latitude)}, ${display(row.longitude)}` : "—";
                    const odometer = present(row[view.metricField || "odometer"])
                        ? `${display(row[view.metricField || "odometer"])} ${row[view.metricUnits || "odometer_units"] || "(unit unknown)"}` : "—";
                    const state = present(row[view.engineField || "engine_running"])
                        ? display(row[view.engineField || "engine_running"]) : (view.missingState || "Unknown");
                    const colour = state === "Running" ? "green" : "gray";

                    return `<tr data-name="${esc(row.name)}">
                        ${view.snapshots ? `<td>${kobelcoTimestamp(row.snapshot_timestamp)}</td>` : ""}
                        <td>${timestamp(row.location_timestamp)}</td>
                        <td>${esc(gps)}</td><td>${esc(odometer)}</td>
                        <td><span class="indicator-pill ${colour}">${esc(state)}</span></td>
                        <td>${timestamp(row.engine_status_timestamp)}</td>
                        <td>${timestamp(row.fetched_at)}</td>
                        ${view.snapshots ? `<td>${kobelcoStatus(row, ["latitude", "longitude", "altitude", "engine_status"])}</td>` : ""}
                    </tr>`;
                }).join("");

                machineGroups.push(`<details class="mio-location-machine">
                    <summary>
                        <strong>${esc(rows[0].fleet_number || "Unmapped")}</strong>
                        <span class="mio-muted">${rows.length} stored ${rows.length === 1 ? "record" : "records"}</span>
                    </summary>
                    <table class="mio-table"><thead><tr>
                        ${view.snapshots ? "<th>Snapshot (SAST)</th>" : ""}
                        <th>GPS Timestamp (SAST)</th><th>GPS Coordinates</th>
                        <th>${esc(view.metricLabel || "Odometer")}</th><th>Reported Engine Status</th>
                        <th>Engine Timestamp (SAST)</th><th>ERP Pull (SAST)</th>
                        ${view.snapshots ? "<th>Data Quality</th>" : ""}
                    </tr></thead><tbody>${records}</tbody></table>
                </details>`);
            }

            groups.push(`<details class="mio-location-date">
                <summary>
                    <strong>${esc(dateLabel)}</strong>
                    <span class="mio-group-count">${machines.size} ${machines.size === 1 ? "machine" : "machines"}</span>
                </summary>${machineGroups.join("")}
            </details>`);
        }

        $("#mio-table").html(groups.length
            ? `<div style="display:flex;justify-content:flex-end;gap:8px;margin-bottom:10px">
                <button type="button" class="btn btn-default btn-sm" id="mio-location-expand-all">Expand All</button>
                <button type="button" class="btn btn-default btn-sm" id="mio-location-collapse-all">Collapse All</button>
            </div>
            <div class="mio-location-tree">${groups.join("")}</div>`
            : '<div class="mio-empty">No records found.</div>');
    }

    function renderBellFaultTree(data) {
        $("#mio-hours-legend").prop("hidden", true);
        $("#mio-table-title").hide();
        $("#mio-note").text(data.note || "").prop("hidden", !data.note);

        const dates = new Map();
        for (const row of data.rows || []) {
            const date = String(row.operational_date || row.occurred_at || "").slice(0, 10);
            const fleet = row.fleet_number || "Unmapped";
            const key = fleet === "Unmapped" ? row.name : fleet;
            if (!dates.has(date)) dates.set(date, new Map());
            const machines = dates.get(date);
            if (!machines.has(key)) machines.set(key, []);
            machines.get(key).push(row);
        }

        const timestamp = value => {
            if (!value) return "—";
            const [date, ...time] = String(value).split(" ");
            return `${esc(date)}<br>${esc(time.join(" "))}`;
        };
        const severityBadge = value => {
            const label = String(value || "").trim();
            const colour = {
                low: "blue", medium: "yellow",
                high: "orange", critical: "red"
            }[label.toLowerCase()] || "gray";
            return `<span class="indicator-pill ${colour}">${esc(label || "Not provided")}</span>`;
        };
        const groups = [];

        for (const date of [...dates.keys()].sort().reverse()) {
            const machines = dates.get(date);
            const label = /^\d{4}-\d{2}-\d{2}$/.test(date)
                ? new Date(...date.split("-").map((part, index) =>
                    Number(part) - (index === 1 ? 1 : 0)
                )).toLocaleDateString("en-ZA", {
                    day: "numeric", month: "long", year: "numeric"
                })
                : "Unclassified date";
            const machineGroups = [];

            for (const key of [...machines.keys()].sort((a, b) =>
                String(a).localeCompare(String(b), undefined, {numeric: true})
            )) {
                const rows = machines.get(key).sort((a, b) =>
                    String(b.occurred_at || "").localeCompare(String(a.occurred_at || "")) ||
                    String(b.retrieved_at || "").localeCompare(String(a.retrieved_at || "")) ||
                    String(a.name).localeCompare(String(b.name))
                );
                const records = rows.map(row => `<tr data-name="${esc(row.name)}">
                    <td>${timestamp(row.occurred_at)}</td>
                    <td>${esc(display(row.fault_code))}</td>
                    <td>${severityBadge(row.severity)}</td>
                    <td>${esc(display(row.description))}</td>
                    <td>${esc(row.fault_source || "Not provided")}</td>
                    <td>${timestamp(row.retrieved_at)}</td>
                </tr>`).join("");

                machineGroups.push(`<details class="mio-location-machine">
                    <summary><strong>${esc(rows[0].fleet_number || "Unmapped")}</strong>
                        <span class="mio-muted">${rows.length} ${rows.length === 1 ? "fault record" : "fault records"}</span>
                    </summary>
                    <table class="mio-table"><colgroup>
                        <col style="width:17%"><col style="width:10%">
                        <col style="width:10%"><col style="width:36%">
                        <col style="width:10%"><col style="width:17%">
                    </colgroup><thead><tr>
                        <th>Bell Fault Time (SAST)</th><th>Fault Code</th>
                        <th>Severity</th><th>Fault Description</th>
                        <th>Controller</th><th>ERP Pull Time (SAST)</th>
                    </tr></thead><tbody>${records}</tbody></table>
                </details>`);
            }

            groups.push(`<details class="mio-location-date">
                <summary><strong>${esc(label)}</strong>
                    <span class="mio-group-count">${machines.size} ${machines.size === 1 ? "machine" : "machines"}</span>
                </summary>${machineGroups.join("")}
            </details>`);
        }

        $("#mio-table").html(groups.length
            ? `<div style="display:flex;justify-content:flex-end;gap:8px;margin-bottom:10px">
                    <button type="button" class="btn btn-default btn-sm" id="mio-fault-expand-all">Expand All</button>
                    <button type="button" class="btn btn-default btn-sm" id="mio-fault-collapse-all">Collapse All</button>
                </div><div class="mio-location-tree mio-fault-tree">${groups.join("")}</div>`
            : '<div class="mio-empty">No fault records found for these filters.</div>'
        );
    }


    function renderBellMetricsTree(data) {
        const metrics = {
            "payload": [
                {
                    "field": "payload",
                    "time": "payload_timestamp",
                    "label": "Cumulative Payload",
                    "timeLabel": "Payload Timestamp",
                    "unitField": "payload_units"
                },
                {
                    "field": "load_count",
                    "time": "load_count_timestamp",
                    "label": "Cumulative Loads",
                    "timeLabel": "Load Timestamp",
                    "unit": "loads"
                }
            ],
            "levels": [
                {
                    "field": "fuel_remaining",
                    "time": "fuel_remaining_timestamp",
                    "label": "Fuel Remaining",
                    "timeLabel": "Fuel Timestamp",
                    "unit": "%"
                },
                {
                    "field": "def_remaining",
                    "time": "def_remaining_timestamp",
                    "label": "DEF Remaining",
                    "timeLabel": "DEF Timestamp",
                    "unit": "%"
                }
            ],
            "regeneration": [
                {
                    "field": "active_regeneration_hours",
                    "time": "active_regeneration_hours_timestamp",
                    "label": "Cumulative Regeneration Hours",
                    "timeLabel": "Bell Measurement",
                    "unit": "h"
                }
            ]
        }[dataset];

        const headers = metrics.map(metric =>
            `<th>${esc(metric.label)}</th><th>${esc(metric.timeLabel)} (SAST)</th>`
        ).join("") + "<th>ERP Pull (SAST)</th><th>Data Quality</th>";
        $("#mio-hours-legend").prop("hidden", true);
        $("#mio-table-title").hide();
        $("#mio-note").text(data.note || "").prop("hidden", !data.note);

        const dates = new Map();
        for (const row of data.rows || []) {
            const date = String(row.operational_date || "").slice(0, 10);
            const fleet = row.fleet_number || "Unmapped";
            const machine = fleet === "Unmapped" ? row.name : fleet;
            if (!dates.has(date)) dates.set(date, new Map());
            const machines = dates.get(date);
            if (!machines.has(machine)) machines.set(machine, []);
            machines.get(machine).push(row);
        }

        const timestamp = value => {
            if (!value) return "—";
            const [date, ...time] = String(value).split(" ");
            return `${esc(date)}<br>${esc(time.join(" "))}`;
        };
        const present = value => value !== null && value !== undefined && value !== "";
        const groups = [];

        for (const date of [...dates.keys()].sort().reverse()) {
            const machines = dates.get(date);
            const dateLabel = /^\d{4}-\d{2}-\d{2}$/.test(date)
                ? new Date(...date.split("-").map((part, index) =>
                    Number(part) - (index === 1 ? 1 : 0)
                )).toLocaleDateString("en-ZA", {
                    day: "numeric", month: "long", year: "numeric"
                })
                : "Unclassified date";
            const machineGroups = [];

            for (const machine of [...machines.keys()].sort((a, b) =>
                String(a).localeCompare(String(b), undefined, {numeric: true})
            )) {
                const rows = machines.get(machine).sort((a, b) =>
                    String(b.fetched_at || "").localeCompare(String(a.fetched_at || "")) ||
                    String(a.name).localeCompare(String(b.name))
                );

                const records = rows.map(row => {
                    let available = 0;
                    let invalid = false;
                    let cells = "";
                    for (const metric of metrics) {
                        const value = row[metric.field];
                        const present = value !== null && value !== undefined && value !== "";
                        const measured = Boolean(row[metric.time]);
                        const numeric = Number(value);
                        const valid = present && Number.isFinite(numeric) && numeric >= 0 &&
                            (metric.unit !== "%" || numeric <= 100);
                        if (measured && valid) available += 1;
                        if (measured && present && !valid) invalid = true;
                        const units = metric.unitField
                            ? row[metric.unitField] || "(unit unknown)" : metric.unit;
                        const reading = measured && present
                            ? `${display(value)} ${units || ""}`.trim() : "—";
                        cells += `<td>${esc(reading)}</td><td>${timestamp(row[metric.time])}</td>`;
                    }

                    let status = "Recorded";
                    if (invalid) status = "Check reading";
                    else if (!available) status = "No reading";
                    else if (available < metrics.length) status = "Partial reading";
                    else if (String(row.data_quality || "").includes("Future")) status = "Check timestamp";
                    else if (String(row.data_quality || "").includes("Stale")) status = "Stale";
                    const colour = status === "Recorded" ? "green" : "orange";

                    return `<tr data-name="${esc(row.name)}">${cells}
                        <td>${timestamp(row.fetched_at)}</td>
                        <td><span class="indicator-pill ${colour}">${esc(status)}</span></td>
                    </tr>`;
                }).join("");

                machineGroups.push(`<details class="mio-location-machine">
                    <summary>
                        <strong>${esc(rows[0].fleet_number || "Unmapped")}</strong>
                        <span class="mio-muted">${rows.length} stored ${rows.length === 1 ? "record" : "records"}</span>
                    </summary>
                    <table class="mio-table"><thead><tr>${headers}</tr></thead><tbody>${records}</tbody></table>
                </details>`);
            }

            groups.push(`<details class="mio-location-date">
                <summary>
                    <strong>${esc(dateLabel)}</strong>
                    <span class="mio-group-count">${machines.size} ${machines.size === 1 ? "machine" : "machines"}</span>
                </summary>${machineGroups.join("")}
            </details>`);
        }

        $("#mio-table").html(groups.length
            ? `<div style="display:flex;justify-content:flex-end;gap:8px;margin-bottom:10px">
                    <button type="button" class="btn btn-default btn-sm" id="mio-metrics-expand-all">Expand All</button>
                    <button type="button" class="btn btn-default btn-sm" id="mio-metrics-collapse-all">Collapse All</button>
                </div><div class="mio-location-tree mio-metrics-tree">${groups.join("")}</div>`
            : '<div class="mio-empty">No records found for these filters.</div>');
    }

    function renderBellPairedTable(data) {
        const metrics = {
            "payload": [
                {field: "payload", time: "payload_timestamp",
                 label: "Cumulative Payload", unitField: "payload_units"}
            ],
            "loads": [
                {field: "load_count", time: "load_count_timestamp",
                 label: "Cumulative Load Count", unit: ""}
            ],
            "idle": [
                {
                    "field": "idle_hours",
                    "time": "idle_hours_timestamp",
                    "label": "Cumulative Idle Hours",
                    "unit": "h"
                }
            ],
            "levels": [
                {
                    "field": "fuel_remaining",
                    "time": "fuel_remaining_timestamp",
                    "label": "Fuel Remaining (%)",
                    "unit": "%"
                },
                {
                    "field": "def_remaining",
                    "time": "def_remaining_timestamp",
                    "label": "DEF Remaining (%)",
                    "unit": "%"
                }
            ]
        }[dataset];
        $("#mio-hours-legend").prop("hidden", true);
        $("#mio-table-title").hide();
        $("#mio-note").text(data.note || "").prop("hidden", !data.note);

        const dates = new Map();
        const measurementKey = (shift, field) => `${shift}|${field}`;
        const rank = (row, metric) => [String(row[metric.time] || ""),
            String(row.fetched_at || ""), String(row.name || "")];
        const newer = (row, previous, metric) => {
            const a = rank(row, metric), b = rank(previous, metric);
            for (let i = 0; i < a.length; i++) {
                if (a[i] !== b[i]) return a[i] > b[i];
            }
            return false;
        };
        for (const row of data.rows || []) {
            const date = String(row.operational_date || "").slice(0, 10);
            const fleet = row.fleet_number || row.name;
            const shift = ["Day", "Night"].includes(row.shift) ? row.shift : "Unknown";
            if (!dates.has(date)) dates.set(date, new Map());
            const machines = dates.get(date);
            if (!machines.has(fleet)) machines.set(fleet, new Map());
            const records = machines.get(fleet);
            for (const metric of metrics) {
                if (!row[metric.time] && (row[metric.field] === null ||
                    row[metric.field] === undefined || row[metric.field] === "")) continue;
                const key = measurementKey(shift, metric.field);
                const previous = records.get(key);
                if (!previous || newer(row, previous, metric)) records.set(key, row);
            }
        }

        const valid = (row, field, time) => {
            const metric = metrics.find(item => item.field === field);
            return row && !String(row.data_quality || "").includes("Conflicting") && row[time] &&
                row[field] !== null && row[field] !== undefined && row[field] !== "" &&
                Number.isFinite(Number(row[field])) && Number(row[field]) >= 0 &&
                (metric.unit !== "%" || Number(row[field]) <= 100);
        };

        const badge = shift => shift === "Unknown" ? ""
            : `<span class="mio-shift-name mio-${shift.toLowerCase()}-name">${shift}</span>`;

        const reading = (row, shift, field, time) => {
            const metric = metrics.find(item => item.field === field);
            const sourceUnits = metric.unitField
                ? row?.[metric.unitField] || "(unit unknown)" : metric.unit;
            const units = /^kilograms?$/i.test(String(sourceUnits || "").trim())
                ? "kg" : sourceUnits;
            const value = valid(row, field, time)
                ? `${display(row[field])} ${units || ""}`.trim() : "—";
            const content = row
                ? `<button type="button" class="btn btn-link btn-xs mio-paired-reading mio-${shift.toLowerCase()}-value"
                    data-record="${esc(row.name)}" title="${esc("Bell: " + (row[time] || "Not provided") + " | ERP pull: " + (row.fetched_at || "Not provided") + " | " + (row.data_quality || "OK"))}"
                    aria-label="${esc(shift + " " + field + " record for " + row.fleet_number)}"
                    style="padding:0;text-decoration:none">${esc(value)}</button>`
                : "<span>—</span>";
            return `<span class="mio-shift-entry">${badge(shift)}${content}</span>`;
        };

        const quality = (records, shift) => {
            const rows = metrics.map(metric => records.get(measurementKey(shift, metric.field)));
            const present = rows.filter(Boolean);
            const available = metrics.filter((metric, i) => valid(rows[i], metric.field, metric.time)).length;
            const messages = present.map(row => String(row.data_quality || "")).join("; ");
            let status = "Recorded";
            if (!present.length) status = data.filters?.import_status ? "—" : "Missing";
            else if (messages.includes("Conflicting")) status = "Conflicting reading";
            else if (present.some(row => row.import_status === "Failed")) status = "Failed";
            else if (/Future|Missing Bell measurement timestamp|Missing ERP pull timestamp|predates/.test(messages)) status = "Check timestamp";
            else if (shift === "Unknown") status = "Shift unavailable";
            else if (metrics.some((metric, i) => rows[i] && rows[i][metric.field] !== null &&
                rows[i][metric.field] !== undefined && rows[i][metric.field] !== "" &&
                !valid(rows[i], metric.field, metric.time))) status = "Check reading";
            else if (!available) status = "No reading";
            else if (messages.includes("Stale at pull")) status = "Stale at pull";
            else if (available < metrics.length) status = "Partial reading";
            const colour = status === "Recorded" ? "green" : status === "Failed" ? "red" : "orange";
            return `<span class="mio-shift-entry">${badge(shift)}
                <span title="${esc(messages)}" class="indicator-pill ${colour}">${esc(status)}</span></span>`;
        };

        const body = [];
        for (const date of [...dates.keys()].sort().reverse()) {
            const machines = dates.get(date);
            const label = /^\d{4}-\d{2}-\d{2}$/.test(date)
                ? new Date(...date.split("-").map((part, index) =>
                    Number(part) - (index === 1 ? 1 : 0)
                )).toLocaleDateString("en-ZA", {
                    day: "numeric", month: "long", year: "numeric"
                })
                : "Unclassified date";
            body.push(`<tr class="mio-date-group" role="button" tabindex="0"
                aria-expanded="true" style="cursor:pointer"><td colspan="${metrics.length + 3}">
                <span class="mio-date-chevron">⌄</span><strong>${esc(label)}</strong>
                <span class="mio-group-count">${machines.size} ${machines.size === 1 ? "machine" : "machines"}</span>
                </td></tr>`);

            for (const fleet of [...machines.keys()].sort((a, b) =>
                String(a).localeCompare(String(b), undefined, {numeric: true})
            )) {
                const records = machines.get(fleet);
                const selected = data.filters?.shift;
                const assigned = [...records.keys()].some(key => key.startsWith("Day|") || key.startsWith("Night|"));
                const shifts = assigned
                    ? (selected && selected !== "All" ? [selected] : ["Day", "Night"])
                    : ["Unknown"];
                const cells = metrics.map(metric =>
                    shifts.map(shift => reading(records.get(measurementKey(shift, metric.field)), shift, metric.field, metric.time))
                );
                cells.push(shifts.map(shift => quality(records, shift)));
                const first = records.values().next().value;
                body.push(`<tr data-name="${esc(first.name)}">
                    <td>${esc(date || "—")}</td><td>${esc(fleet)}</td>
                    ${cells.map(cell => `<td><div class="mio-shift-values">${cell.join("")}</div></td>`).join("")}
                </tr>`);
            }
        }

        $("#mio-table").html(body.length
            ? `<table class="mio-table mio-paired-table"><thead><tr>
                <th>Date</th><th>Fleet Number</th>
                ${metrics.map(metric => `<th>${esc(metric.label)}</th>`).join("")}<th>Data Quality</th>
                </tr></thead><tbody>${body.join("")}</tbody></table>`
            : '<div class="mio-empty">No readings found for these filters.</div>');
    }

    function kobelcoMetrics() {
        return {
            hours: [
                {field: "operating_hours", time: "operating_hours_timestamp", label: "Cumulative Operating Hours", unit: "h"},
                {field: "pto_hours", time: "pto_hours_timestamp", label: "Cumulative PTO Hours", unit: "h"}
            ],
            loads: [{field: "load_count", time: "load_count_timestamp", label: "Cumulative Load Count"}],
            idle: [{field: "idle_hours", time: "idle_hours_timestamp", label: "Cumulative Idle Hours", unit: "h"}],
            levels: [
                {field: "fuel_remaining", time: "fuel_remaining_timestamp", label: "Fuel Remaining (%)", unit: "%"},
                {field: "def_remaining", time: "def_remaining_timestamp", label: "DEF Remaining (%)", unit: "%"}
            ],
            fuel: [
                {field: "fuel_consumption", time: "fuel_consumption_timestamp", label: "Cumulative Fuel Consumption", unitField: "fuel_units"},
                {field: "fuel_used_last24", time: "fuel_used_last24_timestamp", label: "Fuel Used — Last 24 Hours", unitField: "fuel_used_last24_units"}
            ]
        }[dataset];
    }

    function kobelcoTimestamp(value) {
        if (!value) return "—";
        const [date, time] = String(value).split(" ");
        return `<span title="${esc(value)}">${esc(date)}<br><strong>${esc(time || "")}</strong></span>`;
    }

    function kobelcoReading(row, metric) {
        const value = row[metric.field];
        if (value === null || value === undefined || value === "") return "—";
        const unit = metric.unitField ? row[metric.unitField] || "(unit unknown)" : metric.unit || "";
        return esc(`${display(value)} ${unit}`.trim());
    }

    function kobelcoStatus(row, fields) {
        const quality = row.data_quality || "OK";
        const available = fields.filter(field => row[field] !== null && row[field] !== undefined && row[field] !== "").length;
        const status = row.source_time_warning ? "Timestamp warning" : quality.includes("Conflicting") ? "Check reading"
            : quality.includes("Stale") ? "Stale"
            : quality.includes("Future") || /Missing .*timestamp/.test(quality) ? "Check timestamp"
            : !available ? "No reading" : available < fields.length ? "Partial reading" : "Recorded";
        return `<span title="${esc(quality)}" class="indicator-pill ${status === "Recorded" ? "green" : "orange"}">${esc(status)}</span>`;
    }

    function kobelcoHourlyTable(rows, metrics) {
        return `<table class="mio-table mio-kobelco-snapshots"><thead><tr>
            <th>Snapshot (SAST)</th>${metrics.map(metric => `<th>${esc(metric.label)}</th><th>OEM Measurement Time (SAST)</th>`).join("")}
            <th>ERP Pull (SAST)</th><th>Status</th></tr></thead><tbody>
            ${rows.map(row => `<tr data-name="${esc(row.name)}"><td>${kobelcoTimestamp(row.snapshot_timestamp)}</td>
                ${metrics.map(metric => `<td>${kobelcoReading(row, metric)}</td><td>${kobelcoTimestamp(row[metric.time])}</td>`).join("")}
                <td>${kobelcoTimestamp(row.fetched_at)}</td><td>${kobelcoStatus(row, metrics.map(metric => metric.field))}</td>
            </tr>`).join("")}</tbody></table>`;
    }

    function renderKobelcoDailyTable(data) {
        const metrics = kobelcoMetrics();
        const dates = new Map();
        for (const row of data.rows || []) {
            const date = row.operational_date || "";
            if (!dates.has(date)) dates.set(date, new Map());
            const machines = dates.get(date);
            const key = row.fleet_number && row.fleet_number !== "Unmapped" ? row.fleet_number : row.name;
            if (!machines.has(key)) machines.set(key, []);
            machines.get(key).push(row);
        }
        const body = [];
        let group = 0;
        const columns = metrics.length + 3;
        for (const date of [...dates.keys()].sort().reverse()) {
            const machines = dates.get(date);
            const label = /^\d{4}-\d{2}-\d{2}$/.test(date)
                ? new Date(...date.split("-").map((value, index) => Number(value) - (index === 1 ? 1 : 0)))
                    .toLocaleDateString("en-ZA", {day: "numeric", month: "long", year: "numeric"})
                : "Unclassified date";
            body.push(`<tr class="mio-date-group" role="button" tabindex="0" aria-expanded="true"><td colspan="${columns}">
                <span class="mio-date-chevron">⌄</span>${dataset === "hours" ? '<span class="mio-date-icon">▦</span>' : ""}<strong>${esc(label)}</strong>
                <span class="mio-group-count">${machines.size} ${machines.size === 1 ? "machine" : "machines"}</span></td></tr>`);
            let stripe = 0;
            for (const key of [...machines.keys()].sort((a, b) => a.localeCompare(b, undefined, {numeric: true}))) {
                const rows = machines.get(key).sort((a, b) =>
                    String(b.snapshot_timestamp || "").localeCompare(String(a.snapshot_timestamp || "")) ||
                    String(b.fetched_at || "").localeCompare(String(a.fetched_at || "")) ||
                    String(b.name).localeCompare(String(a.name)));
                const row = rows[0];
                group += 1;
                body.push(`<tr data-name="${esc(row.name)}" data-kobelco-daily="${group}" tabindex="0" role="button"
                    aria-expanded="false" class="mio-kobelco-daily-row ${stripe++ % 2 ? "mio-kobelco-striped" : ""}">
                    <td>${esc(date || "—")}</td><td><span class="mio-kobelco-chevron">›</span>${esc(row.fleet_number || "Unmapped")}</td>
                    ${metrics.map(metric => `<td class="mio-kobelco-metric" title="${esc(row[metric.time] || "No source timestamp")}">${kobelcoReading(row, metric)}</td>`).join("")}
                    <td class="mio-kobelco-status">${kobelcoStatus(row, metrics.map(metric => metric.field))}</td></tr>`);
                body.push(`<tr class="mio-kobelco-hourly" hidden><td colspan="${columns}">
                    ${kobelcoHourlyTable(rows, metrics)}</td></tr>`);
            }
        }
        $("#mio-hours-legend").prop("hidden", true);
        $("#mio-table-title").hide();
        $("#mio-note").text(data.note || "").prop("hidden", !data.note);
        $("#mio-table").html(body.length
            ? `<div class="mio-inspection-actions"><button class="btn btn-default btn-sm" id="mio-metrics-expand-all">Expand All</button>
                <button class="btn btn-default btn-sm" id="mio-metrics-collapse-all">Collapse All</button></div>
                <table class="mio-table mio-paired-table mio-kobelco-daily"><thead><tr><th>Date</th><th>Fleet Number</th>
                    ${metrics.map(metric => `<th class="mio-kobelco-metric">${esc(metric.label)}</th>`).join("")}<th class="mio-kobelco-status">${dataset === "hours" || dataset === "fuel" ? "Status" : "Data Quality"}</th>
                </tr></thead><tbody>${body.join("")}</tbody></table>`
            : '<div class="mio-empty">No readings found for these filters.</div>');
    }

    function renderMPITree(data) {
        renderFleetTotals(data.rows);
        $("#mio-hours-legend").prop("hidden", true);
        $("#mio-table-title").hide();
        $("#mio-note").text("Latest stored result per vehicle. Dates use MPI Position Time; ERP updates do not establish position freshness. Shift and import-status filters do not apply to MPI.").prop("hidden", false);
        const dates = new Map();
        for (const row of data.rows) {
            const day = row.operational_date || "";
            if (!dates.has(day)) dates.set(day, []);
            dates.get(day).push(row);
        }
        const fields = data.fields.filter(field => !["fleet_number", "site", "operational_date", "data_quality"].includes(field.fieldname));
        const groups = [...dates.keys()].sort().reverse().map(day => {
            const rows = dates.get(day).sort((a, b) => String(a.fleet_number).localeCompare(String(b.fleet_number), undefined, {numeric: true}));
            const machines = rows.map(row => {
                const cells = fields.map(field => {
                    const value = row[field.fieldname];
                    if (field.fieldname === "position_status") {
                        const colour = value === "Current position" ? "green" : "orange";
                        return `<td class="mio-mpi-status"><span class="indicator-pill ${colour}" title="${esc(row.data_quality || "")}">${esc(display(value))}</span></td>`;
                    }
                    if (["position_timestamp", "modified"].includes(field.fieldname)) return `<td>${kobelcoTimestamp(value)}</td>`;
                    return `<td>${esc(display(value))}</td>`;
                }).join("");
                return `<details class="mio-location-machine"><summary>
                    <strong>${esc(row.fleet_number || "Unmapped")}</strong>
                    <span class="mio-muted">${esc(row.site || "Site unavailable")} · Latest stored result</span>
                    </summary><div class="mio-mpi-table-wrap"><table class="mio-table mio-mpi-telemetry"><thead><tr>${fields.map(field => `<th${field.fieldname === "position_status" ? ' class="mio-mpi-status"' : ""}>${esc(field.label)}</th>`).join("")}</tr></thead>
                    <tbody><tr data-name="${esc(row.name)}">${cells}</tr></tbody></table></div></details>`;
            }).join("");
            return `<details class="mio-location-date" open><summary><strong>${esc(day || "Position date unavailable")}</strong>
                <span class="mio-group-count">${rows.length} ${rows.length === 1 ? "vehicle" : "vehicles"}</span>
                </summary>${machines}</details>`;
        });
        $("#mio-table").html(groups.length ? `<div class="mio-inspection-actions">
            <button type="button" class="btn btn-default btn-sm" id="mio-location-expand-all">Expand All</button>
            <button type="button" class="btn btn-default btn-sm" id="mio-location-collapse-all">Collapse All</button>
            </div><div class="mio-location-tree mio-mpi-tree">${groups.join("")}</div>` : '<div class="mio-empty">No records found.</div>');
    }

    function renderTable(data) {
        if (oem === "MPI" && ["location", "activity"].includes(dataset)) {
            renderMPITree(data);
            return;
        }
        if (oem === "KOBELCO" && ["hours", "location", "loads", "idle", "levels", "fuel"].includes(dataset)) {
            renderFleetTotals(data.rows);
            if (dataset === "location") {
                renderBellLocationTree(data, {metricField: "altitude", metricUnits: "altitude_units",
                    metricLabel: "Altitude", engineField: "engine_status", sortField: "snapshot_timestamp",
                    missingState: "—", snapshots: true});
            } else {
                renderKobelcoDailyTable(data);
            }
            return;
        }
        if (oem === "BELL" && ["payload", "loads", "idle", "levels"].includes(dataset)) {
            renderBellPairedTable(data);
            return;
        }
        if (oem === "BELL" && ["regeneration"].includes(dataset)) {
            renderBellMetricsTree(data);
            return;
        }
        if (oem === "BELL" && dataset === "faults") {
            renderBellFaultTree(data);
            return;
        }
        if (oem === "BELL" && dataset === "location") {
            renderBellLocationTree(data);
            return;
        }
        if (oem === "BELL" && dataset === "fuel") {
            renderBellFuelTable(data);
            return;
        }
        renderFleetTotals(data.rows);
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
            if (["BELL", "KOBELCO", "MPI"].includes(oem) && dataset === "fleet" && field.fieldname === "mapping_status") {
                const colour = {"Mapped": "green", "Unmapped": "red", "Non-reporting": "orange"}[value];
                if (colour) return `<span class="indicator-pill ${colour}">${esc(value)}</span>`;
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
            <table class="mio-table${oem === "MPI" ? " mio-mpi-fleet" : ""}">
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


    function renderBellFuelTable(data) {
        $("#mio-hours-legend").prop("hidden", true);
        $("#mio-table-title").hide();
        $("#mio-note").text(data.note || "").prop("hidden", !data.note);

        const dates = new Map();
        for (const row of data.rows || []) {
            if (!["Day", "Night"].includes(row.shift)) continue;
            const date = row.operational_date || "";
            const fleet = row.fleet_number || row.name;
            if (!dates.has(date)) dates.set(date, new Map());
            const machines = dates.get(date);
            if (!machines.has(fleet)) machines.set(fleet, new Map());
            const shift = ["Day", "Night"].includes(row.shift) ? row.shift : "Unconfirmed";
            machines.get(fleet).set(shift, row);
        }

        const colours = {Success: "green", Failed: "red", Missing: "orange"};
        const body = [];
        for (const date of [...dates.keys()].sort().reverse()) {
            const machines = dates.get(date);
            const label = /^\d{4}-\d{2}-\d{2}$/.test(date)
                ? new Date(...date.split("-").map((value, index) =>
                    Number(value) - (index === 1 ? 1 : 0)
                )).toLocaleDateString("en-ZA", {
                    day: "numeric", month: "long", year: "numeric"
                })
                : "Unclassified date";

            body.push(`<tr class="mio-date-group" role="button" tabindex="0"
                aria-expanded="true" style="cursor:pointer">
                <td colspan="4"><span class="mio-date-chevron">⌄</span>
                <strong>${esc(label)}</strong>
                <span class="mio-group-count">${machines.size} machines</span></td>
            </tr>`);

            for (const fleet of [...machines.keys()].sort((a, b) =>
                String(a).localeCompare(String(b), undefined, {numeric: true})
            )) {
                const records = machines.get(fleet);
                const selectedShift = data.filters?.shift;
                const shifts = selectedShift && selectedShift !== "All"
                    ? [selectedShift] : ["Day", "Night"];

                const readings = [];
                const statuses = [];
                for (const shift of shifts) {
                    const row = records.get(shift);
                    const key = shift.toLowerCase();
                    const name = `<span class="mio-shift-name mio-${key}-name">${esc(shift)}</span>`;
                    const value = row?.fuel_consumed;
                    const reading = value === null || value === undefined || value === ""
                        ? "—" : display(value);
                    const content = row
                        ? `<button type="button" class="btn btn-link btn-xs mio-fuel-reading mio-${key}-value"
                            data-record="${esc(row.name)}" aria-label="${esc(shift + " record for " + fleet)}"
                            style="padding:0;text-decoration:none">${esc(reading)}</button>`
                        : '<span>—</span>';

                    readings.push(`<span class="mio-shift-entry">${name}${content}</span>`);
                    const status = row?.fuel_status || (data.filters?.import_status ? "—" : "Missing");
                    statuses.push(`<span class="mio-shift-entry">${name}
                        <span class="indicator-pill ${colours[status] || "orange"}">${esc(status)}</span>
                    </span>`);
                }

                const first = records.values().next().value;
                body.push(`<tr data-name="${esc(first.name)}">
                    <td>${esc(date || "—")}</td><td>${esc(fleet)}</td>
                    <td><div class="mio-shift-values">${readings.join("")}</div></td>
                    <td><div class="mio-shift-values">${statuses.join("")}</div></td>
                </tr>`);
            }
        }

        $("#mio-table").html(body.length
            ? `<table class="mio-table mio-fuel-table"><thead><tr>
                <th>Date</th><th>Fleet Number</th>
                <th>Shift Fuel Reading (L)</th><th>Status</th>
                </tr></thead><tbody>${body.join("")}</tbody></table>`
            : '<div class="mio-empty">No records found.</div>'
        );
    }

    function renderBellHoursTable(data) {
        const rows = [...(data.rows || [])].sort((a, b) => {
            const dateA = String(a.shift_date || "9999-99-99");
            const dateB = String(b.shift_date || "9999-99-99");

            return dateB.localeCompare(dateA) ||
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

        const shiftStatus = value => {
            if (value === "Failed") return "Failed";
            if (value === "Missing" || value === null ||
                value === undefined || value === "") return "Missing";
            return Number.isFinite(Number(value)) && Number(value) >= 0
                ? "Success" : "Check reading";
        };

        const shiftCell = (label, value, shift) => {
            const formatted = shiftStatus(value) === "Success"
                ? Number(value).toFixed(2) : "—";
            return `<span class="mio-shift-entry">
                <span class="mio-shift-name mio-${shift}-name">${label}</span>
                <span class="mio-shift-value mio-${shift}-value">${esc(formatted)}</span>
            </span>`;
        };

        const statusCell = (label, value, shift) => {
            const status = shiftStatus(value);
            const colour = {
                Success: "green", Failed: "red", Missing: "orange"
            }[status] || "orange";
            return `<span class="mio-shift-entry">
                <span class="mio-shift-name mio-${shift}-name">${label}</span>
                <span class="indicator-pill ${colour}">${esc(status)}</span>
            </span>`;
        };

        let currentDate = null;
        const body = [];

        rows.forEach(row => {
            const date = String(row.shift_date || "");

            if (date !== currentDate) {
                currentDate = date;

                const count = counts.get(date)?.size || 0;

                body.push(`
                    <tr class="mio-date-group" role="button" tabindex="0" aria-expanded="true" style="cursor:pointer">
                        <td colspan="5">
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
                    <td class="mio-hours-status">
                        <div class="mio-shift-values">
                            ${statusCell("Day", row.day_hours, "day")}
                            ${statusCell("Night", row.night_hours, "night")}
                        </div>
                    </td>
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
                        <th>Total Machine Hours</th><th>Status</th>
                    </tr>
                </thead>
                <tbody>${body.join("")}</tbody>
            </table>
        `);
    }

    function renderFleetTotals(rows) {
        const isFleet = ["BELL", "KOBELCO", "MPI"].includes(oem) && dataset === "fleet";
        $body.find(".mio-results-heading").css("display", ["KOBELCO", "MPI"].includes(oem) && !isFleet ? "none" : "flex");
        $("#mio-table-title").toggle(!isFleet);
        $("#mio-fleet-totals").toggle(isFleet);
        if (!isFleet) return;

        $("#mio-hours-legend").prop("hidden", true);
        const statuses = [["Mapped", "green"], ["Unmapped", "red"]];
        if (oem === "BELL") statuses.push(["Non-reporting", "orange"]);
        $("#mio-fleet-totals").html(statuses.map(([label, colour]) => {
            const count = rows
                ? rows.filter(row => row.mapping_status === label).length
                : "—";
            return `<span class="indicator-pill ${colour}">${label}<strong style="margin-left:8px">${count}</strong></span>`;
        }).join(""));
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
            {
                fieldname: "site", label: "Site", fieldtype: "MultiSelectList",
                placeholder: "All sites",
                get_data: txt => frappe.db.get_link_options("Location", txt)
            },
            {fieldname: "date_from", label: "From Date", fieldtype: "Date"},
            {fieldname: "date_to", label: "To Date", fieldtype: "Date"},
            {fieldname: "shift", label: "Shift", fieldtype: "Select", options: "All\nDay\nNight", default: "All"},
            {fieldname: "import_status", label: "Import Status", fieldtype: "Select", options: "All\nSuccess\nNo Fuel Reading\nFailed\nStale", default: "All"},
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
                            const value = control.get_value() || "";
                            const next = ["shift", "import_status"].includes(name) && value === "All" ? "" : value;
                            if (JSON.stringify(filters[name]) === JSON.stringify(next)) return;
                            filters[name] = next;
                            queueFilterRefresh();
                            if (name === "site") {
                                try {
                                    window.localStorage.setItem(siteStorageKey, JSON.stringify(filters.site));
                                } catch {
                                    // The filter still works when browser storage is unavailable.
                                }
                            }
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
                    control.$input?.on("input", queueFilterRefresh);
                }
            });
        });
    }

    function readFilterControls() {
        Object.keys(filterControls).forEach(name => {
            const control = filterControls[name];
            filters[name] = (name === "fleet_number" ? control.$input?.val() : control.get_value()) || "";
        });

        if (filters.shift === "All") filters.shift = "";
        if (filters.import_status === "All") filters.import_status = "";

        return filters;
    }

    function queueFilterRefresh() {
        clearTimeout(refreshTimer);
        refreshTimer = setTimeout(applyFilters, 300);
    }

    function applyFilters() {
        clearTimeout(refreshTimer);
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
        $("#mio-details-panel").prop("hidden", false);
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
        $body.on("click keydown", "#mio-table [data-kobelco-daily]", function(e) {
            if (e.type === "keydown" && !["Enter", " "].includes(e.key)) return;
            e.preventDefault();
            e.stopImmediatePropagation();
            const $row = $(this);
            const expand = $row.attr("aria-expanded") !== "true";
            $row.attr("aria-expanded", String(expand));
            $row.find(".mio-kobelco-chevron").text(expand ? "⌄" : "›");
            $row.next(".mio-kobelco-hourly").prop("hidden", !expand).toggle(expand);
        });
        $body.on("click", "#mio-metrics-expand-all, #mio-metrics-collapse-all", function() {
            if (oem !== "KOBELCO") return;
            const expand = this.id === "mio-metrics-expand-all";
            $("#mio-table .mio-date-group").attr("aria-expanded", String(expand));
            $("#mio-table .mio-date-chevron").text(expand ? "⌄" : "›");
            $("#mio-table [data-kobelco-daily]").toggle(expand).attr("aria-expanded", String(expand));
            $("#mio-table .mio-kobelco-chevron").text(expand ? "⌄" : "›");
            $("#mio-table .mio-kobelco-hourly").prop("hidden", !expand).toggle(expand);
        });
        $body.on("click", "#mio-table .mio-paired-reading", function(e) {
            e.stopPropagation();
            const name = $(this).attr("data-record");
            $(this).closest("tr").attr("data-name", name);
            loadRecord(name);
        });

        $body.on("click", "#mio-metrics-expand-all, #mio-metrics-collapse-all", function() {
            const expand = this.id === "mio-metrics-expand-all";
            $body.find(".mio-metrics-tree details").prop("open", expand);
        });

        $body.on("click", "#mio-fault-expand-all, #mio-fault-collapse-all", function() {
            const expand = this.id === "mio-fault-expand-all";
            $body.find(".mio-fault-tree details").prop("open", expand);
        });

        $body.on("click", "#mio-location-expand-all, #mio-location-collapse-all", function() {
            const expand = this.id === "mio-location-expand-all";
            $body.find(".mio-location-tree details").prop("open", expand);
        });

        $body.on("click", "#mio-table .mio-fuel-reading", function(e) {
            e.stopPropagation();
            const name = $(this).attr("data-record");
            $(this).closest("tr").attr("data-name", name);
            loadRecord(name);
        });

        $body.on("click", "#mio-close-details", function() {
            selected = null;
            $("#mio-details-panel").prop("hidden", true);
            $("#mio-details").empty();
            $("#mio-table tr.selected").removeClass("selected");
        });

        $body.on("click keydown", "#mio-table .mio-date-group", function(e) {
            if (e.type === "keydown" && !["Enter", " "].includes(e.key)) return;
            e.preventDefault();
            const $group = $(this);
            const expand = $group.attr("aria-expanded") !== "true";
            $group.attr("aria-expanded", String(expand));
            $group.nextUntil(".mio-date-group").toggle(expand);
            if (oem === "KOBELCO") {
                $group.nextUntil(".mio-date-group").filter(".mio-kobelco-hourly").each(function() {
                    $(this).toggle(expand && $(this).prev().attr("aria-expanded") === "true");
                });
            }
            $group.find(".mio-date-chevron").text(expand ? "⌄" : "›");
        });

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


        $body.on("keydown", "#mio-filter-controls input", function(e) {
            if (e.key === "Enter") applyFilters();
        });

        $body.on("click", "#mio-export", function() {
            readFilterControls();
            if (!dataset) return;
            const args = new URLSearchParams({oem, dataset, filters: JSON.stringify(filters)});
            window.open("/api/method/engineering.controllers.machine_iot_api_engine.export_excel?" + args.toString(), "_blank", "noopener");
        });

        $body.on("click", "#mio-table tr[data-name]", function() {
            loadRecord($(this).attr("data-name"));
        });
    }

    renderShell();
};
