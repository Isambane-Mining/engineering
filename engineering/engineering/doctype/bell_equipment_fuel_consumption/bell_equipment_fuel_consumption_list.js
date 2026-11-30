frappe.listview_settings["Bell Equipment Fuel Consumption"] = {
    add_fields: ["record_title", "asset", "import_status"],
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
