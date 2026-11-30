frappe.listview_settings["Bell Operating Hours Reading"] = {
    add_fields: ["record_title", "asset", "import_status"],
    onload(listview) {
        // Keep the default even when saved layouts or Clear Filters replace the
        // filter bar. This only affects this list instance, never report queries.
        const get_filters = listview.get_filters_for_args.bind(listview);
        let show_duplicates;
        listview.get_filters_for_args = () => {
            const filters = get_filters();
            if (!show_duplicates?.get_value()) {
                filters.push([listview.doctype, "duplicate_of", "is", "not set"]);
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
        // ListFilter treats every registered page field as a database column.
        // This is a display control, so leave it out of standard query filters.
        delete listview.page.fields_dict.show_historical_duplicates;
    },
    get_indicator(doc) {
        const status = doc.import_status;
        if (status === "Success") {
            return [__("Success"), "green", "import_status,=,Success"];
        }
        if (status === "Failed") {
            return [__("Failed"), "red", "import_status,=,Failed"];
        }
        return [__("Unknown"), "orange", "import_status,=,"];
    }
};
