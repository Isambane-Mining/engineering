frappe.query_reports["Availability & Utilisation Report"] = {
  tree: true,
  name_field: "asset_category",
  initial_depth: 1,

  filters: [
    {
      fieldname: "site",
      label: "Site",
      fieldtype: "Link",
      options: "Location",
      reqd: 0
    },
    {
      fieldname: "from_date",
      label: "Start Date",
      fieldtype: "Date",
      reqd: 1,
      default: frappe.datetime.add_days(frappe.datetime.get_today(), -7)
    },
    {
      fieldname: "to_date",
      label: "End Date",
      fieldtype: "Date",
      reqd: 1,
      default: frappe.datetime.get_today()
    },

    {
      fieldname: "all_sites",
      label: "All Sites",
      fieldtype: "Check",
      default: 0
    }
  ]
};