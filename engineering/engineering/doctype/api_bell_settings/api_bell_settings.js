const bell_manual_buttons = [
    "test_connection", "fetch_fleet", "sync_now", "pull_fault_codes",
    "pull_fuel_consumption", "pull_operating_hours_now"
];

function bell_apply_server_state(frm, state) {
    frm._bell_manual_state = state;
    frm._bell_state_received = performance.now();
    frm._bell_status_known = true;
    bell_render_buttons(frm);
}

function bell_remaining(frm) {
    const state = frm._bell_manual_state;
    if (!state) return 0;
    return Math.max(0, Math.ceil((state.retry_after || 0) -
        (performance.now() - frm._bell_state_received) / 1000));
}

function bell_render_buttons(frm) {
    const remaining = bell_remaining(frm);
    const active = frm._bell_manual_state?.active;
    const waiting = !frm._bell_status_known || frm._bell_request_pending;
    const can_write = frm.perm.some(p => p.write);
    const suffix = active ? __("In progress") : remaining ?
        `${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, "0")}` :
        waiting ? __("Checking...") : "";
    frm._bell_button_labels ||= {};
    bell_manual_buttons.forEach(name => {
        const control = frm.fields_dict[name];
        if (!control) return;
        frm._bell_button_labels[name] ||= control.df.label;
        control.$input?.prop("disabled", !can_write || waiting || active || remaining > 0 ||
            (name !== "test_connection" && !frm.doc.enabled));
        control.$input?.text(__(frm._bell_button_labels[name]) + (suffix ? ` (${suffix})` : ""));
    });
}

function bell_refresh_server_state(frm) {
    if (frm._bell_status_pending) return;
    frm._bell_status_pending = true;
    frappe.call({
        method: "engineering.controllers.bell_manual.get_button_status",
        callback(r) {
            if (r.message) bell_apply_server_state(frm, r.message);
        },
        always() { frm._bell_status_pending = false; }
    });
}

function bell_settings_action(frm, method, label) {
    if (frm.is_dirty()) {
        frappe.msgprint(__("Save Bell Settings before contacting the API."));
        return;
    }
    if (frm._bell_request_pending || !frm._bell_status_known ||
        frm._bell_manual_state?.active || bell_remaining(frm) > 0) {
        bell_refresh_server_state(frm);
        return;
    }
    // Suppress a second browser click immediately; the server independently
    // reserves the same site-wide timer for every user and every endpoint.
    frm._bell_request_pending = true;
    bell_render_buttons(frm);
    frappe.call({
        method: `engineering.controllers.bell.${method}`,
        type: "POST",
        freeze: true,
        freeze_message: __("Contacting Bell..."),
        callback(r) {
            if (!r.message) return;
            if (r.message.manual_state) bell_apply_server_state(frm, r.message.manual_state);
            let message = r.message.message || "Operation completed.";
            if (r.message.blocked && r.message.retry_at) {
                const retry = new Intl.DateTimeFormat(undefined, {
                    dateStyle: "short", timeStyle: "medium",
                    timeZone: frappe.boot?.time_zone?.user || "Africa/Johannesburg"
                }).format(new Date(r.message.retry_at * 1000));
                message += ` ${__("Retry at {0}", [retry])}`;
            }
            frappe.msgprint({
                title: __(label),
                indicator: r.message.blocked ? "orange" : r.message.ok ? "green" : "red",
                message: frappe.utils.escape_html(message)
            });
            if (!r.message.blocked) frm.reload_doc();
        },
        always() {
            frm._bell_request_pending = false;
            bell_render_buttons(frm);
            bell_refresh_server_state(frm);
        }
    });
}

frappe.ui.form.on("API Bell Settings", {
    refresh(frm) {
        const can_write = frm.perm.some(p => p.write);

        frm.fields_dict.test_connection.$input?.prop("disabled", !can_write);
        frm.fields_dict.fetch_fleet.$input?.prop(
            "disabled", !can_write || !frm.doc.enabled
        );
        frm.fields_dict.sync_now.$input?.prop(
            "disabled", !can_write || !frm.doc.enabled
        );
        frm.fields_dict.pull_operating_hours_now.$input?.prop(
            "disabled", !can_write || !frm.doc.enabled
        );

        frm.fields_dict.machine_mappings.grid.cannot_add_rows = true;
        frm.fields_dict.machine_mappings.grid.cannot_delete_rows = true;

        frm.fields_dict.username.$input?.attr("autocomplete", "off");
        frm.fields_dict.password.$input?.attr("autocomplete", "new-password");
        frm.fields_dict.client_secret.$input?.attr("autocomplete", "new-password");

        frappe.meta.get_docfield(
            "Bell Machine Mapping", "mapping_status"
        ).formatter = value => {
            const mapped = value === "Mapped";
            return `<span class="indicator-pill ${mapped ? "green" : "orange"}">${mapped ? __("Mapped") : __("Unmapped")}</span>`;
        };

        frm.add_custom_button(
            __("Results"),
            () => frappe.set_route("List", "Bell Results")
        );
    },

    enabled(frm) {
        frm.refresh_fields();
    },

    test_connection(frm) {
        bell_settings_action(frm, "test_connection", "Test Connection");
    },

    fetch_fleet(frm) {
        bell_settings_action(frm, "fetch_fleet", "Fetch Fleet");
    },

    sync_now(frm) {
        bell_settings_action(frm, "sync_now", "Sync Now");
    }
});

frappe.ui.form.on("Bell Machine Mapping", {
    asset(frm, cdt, cdn) {
        const row = locals[cdt][cdn];

        frappe.model.set_value(
            cdt, cdn, "mapping_status",
            row.asset ? "Mapped" : "Unmapped"
        );
    }
});

frappe.ui.form.on("API Bell Settings", {
    pull_fault_codes(frm) {
        bell_settings_action(frm, "pull_fault_codes", "Pull Fault Codes");
    },

    pull_fuel_consumption(frm) {
        bell_settings_action(frm, "pull_fuel_consumption", "Pull Fuel Consumption");
    }
});

frappe.ui.form.on("API Bell Settings", {
    refresh(frm) {
        [
            "fault_codes_status",
            "fuel_consumption_status"
        ].forEach(fieldname => {
            const df = frappe.meta.get_docfield(
                "Bell Machine Mapping", fieldname
            );

            if (df) {
                df.formatter = value => {
                    const color = value === "Not Reporting"
                        ? "red"
                        : value === "Reporting"
                            ? "green"
                            : "gray";

                    return `<span class="indicator-pill ${color}">
                        ${__(value || "Not Checked")}
                    </span>`;
                };
            }
        });
    }
});

frappe.ui.form.on("API Bell Settings", {
    view_fault_code_records(frm) {
        frappe.set_route("List", "Bell Equipment Fault Codes");
    },

    view_fuel_consumption_records(frm) {
        frappe.set_route("List", "Bell Equipment Fuel Consumption");
    },

    view_active_regeneration_records(frm) {
        frappe.set_route("List", "Bell Results");
    }
});

frappe.ui.form.on("API Bell Settings", {
    pull_operating_hours_now(frm) {
        bell_settings_action(
            frm,
            "pull_fuel_and_operating_hours_now",
            "Pull Fuel & Operating Hours"
        );
    }
});


frappe.ui.form.on("API Bell Settings", {
    refresh(frm) {
        const indicators = [
            ["last_fuel_consumption_status", "fuel_consumption_status_indicator"],
            ["last_operating_hours_status", "operating_hours_status_indicator"],
        ];

        const colors = {
            Success: "green",
            Failed: "red",
            Partial: "orange",
            Queued: "blue",
            "Never Run": "gray",
        };

        indicators.forEach(([status_field, html_field]) => {
            const status = frm.doc[status_field] || "Never Run";
            const color = colors[status] || "gray";
            const wrapper = frm.fields_dict[html_field]?.$wrapper;

            if (wrapper) {
                wrapper.html(
                    `<span class="indicator-pill ${color}">${
                        frappe.utils.escape_html(status)
                    }</span>`
                );
            }
        });
    },
});

frappe.ui.form.on("API Bell Settings", {
    refresh(frm) {
        clearInterval(frm._bell_timer);
        // A reload always reads the server reservation, never a browser timer.
        frm._bell_status_known = false;
        bell_render_buttons(frm);
        bell_refresh_server_state(frm);
        let ticks = 0;
        frm._bell_timer = setInterval(() => {
            if (cur_frm !== frm) {
                clearInterval(frm._bell_timer);
                return;
            }
            bell_render_buttons(frm);
            if (++ticks % 10 === 0) bell_refresh_server_state(frm);
        }, 1000);
    },
    enabled(frm) { bell_render_buttons(frm); }
});
