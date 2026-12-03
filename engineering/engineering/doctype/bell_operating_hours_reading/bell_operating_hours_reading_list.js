frappe.listview_settings["Bell Operating Hours Reading"] = {
    add_fields: ["record_title", "asset", "import_status"],
    onload(listview) {
        // Keep the default even when saved layouts or Clear Filters replace the
        // filter bar. This only affects this list instance, never report queries.
        const get_filters = listview.get_filters_for_args.bind(listview);
        let show_duplicates;
        let show_resolved;
        let active_names;
        let loading;
        const refresh = listview.refresh.bind(listview);
        listview.refresh = async (...args) => {
            if (!show_duplicates?.get_value() && !show_resolved?.get_value()) {
                if (!loading) loading = (async () => {
                    const result = await frappe.call({
                        method: "engineering.controllers.bell_import_history.get_active_names"
                    });
                    active_names = result.message || [];
                })();
                try { await loading; } finally { loading = null; }
            }
            return refresh(...args);
        };
        listview.get_filters_for_args = () => {
            const filters = get_filters();
            if (!show_duplicates?.get_value()) {
                filters.push([listview.doctype, "duplicate_of", "is", "not set"]);
            }
            if (!show_resolved?.get_value()) {
                filters.push([listview.doctype, "import_status", "!=", "Resolved"]);
            }
            if (!show_duplicates?.get_value() && !show_resolved?.get_value()) {
                filters.push([listview.doctype, "name", "in", active_names || []]);
            }
            return filters;
        };
        show_duplicates = listview.page.add_field({
            fieldname: "show_historical_duplicates",
            label: __("Show Historical Duplicates"),
            fieldtype: "Check",
            default: 0,
            change() {
                if (!show_duplicates) return;
                listview.start = 0;
                listview.refresh();
            }
        });
        show_resolved = listview.page.add_field({
            fieldname: "show_resolved_attempts",
            label: __("Show Resolved Attempts"),
            fieldtype: "Check",
            default: 0,
            change() {
                if (!show_resolved) return;
                listview.start = 0;
                listview.refresh();
            }
        });
        delete listview.page.fields_dict.show_resolved_attempts;
        // ListFilter treats every registered page field as a database column.
        // This is a display control, so leave it out of standard query filters.
        delete listview.page.fields_dict.show_historical_duplicates;
    },
    get_indicator(doc) {
        const status = doc.import_status;
        if (status === "Success") {
            return [__("Success"), "green", "import_status,=,Success"];
        }
        if (status === "Resolved") {
            return [__("Resolved"), "gray", "import_status,=,Resolved"];
        }
        if (status === "No Hours") {
            return [__("No Hours"), "orange", "import_status,=,No Hours"];
        }
        if (status === "Failed") {
            return [__("Failed"), "red", "import_status,=,Failed"];
        }
        return [__("Unknown"), "orange", "import_status,=,"];
    }
};
