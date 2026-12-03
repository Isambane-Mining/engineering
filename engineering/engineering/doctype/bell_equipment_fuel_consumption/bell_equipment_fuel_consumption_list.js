frappe.listview_settings["Bell Equipment Fuel Consumption"] = {
    add_fields: ["record_title", "asset", "import_status"],
    onload(listview) {
        const get_filters=listview.get_filters_for_args.bind(listview);
        const refresh=listview.refresh.bind(listview);
        let names=[],show_history,loading;
        listview.refresh=async (...args) => {
            if (!show_history?.get_value()) {
                if (!loading) loading=frappe.call({method:'engineering.controllers.bell_fuel_history.get_active_names'})
                    .then(result => { names=result.message || []; });
                try { await loading; } finally { loading=null; }
            }
            return refresh(...args);
        };
        listview.get_filters_for_args=() => {
            const filters=get_filters();
            if (!show_history?.get_value()) filters.push([listview.doctype,'name','in',names]);
            return filters;
        };
        show_history=listview.page.add_field({fieldname:'show_fuel_history',label:__('Show Historical Records'),
            fieldtype:'Check',default:0,change() {
                if (!show_history) return;
                listview.start=0;listview.refresh();
            }});
        delete listview.page.fields_dict.show_fuel_history;
    },
    get_indicator(doc) {
        const status = doc.import_status;
        if (status === "Success") {
            return [__("Success"), "green", "import_status,=,Success"];
        }
        if (status === "No Fuel Reading") {
            return [__("No Fuel Reading"), "orange", "import_status,=,No Fuel Reading"];
        }
        if (status === "Failed") {
            return [__("Failed"), "red", "import_status,=,Failed"];
        }
        return [__("Unknown"), "orange", "import_status,=,"];
    }
};
