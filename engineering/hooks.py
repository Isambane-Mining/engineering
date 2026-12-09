app_name = "engineering"
app_title = "Engineering"
app_publisher = "BuFf0k"
app_description = "Engineering Workflows and Maintenance Tasks"
app_email = "buff0k@buff0k.co.za"
app_license = "mit"
required_apps = ["frappe/erpnext", "buff0k/ir"]
source_link = "http://github.com/buff0k/engineering"
app_logo_url = "/assets/engineering/images/is-logo.png"
app_home = "/desk/engineering"


standard_portal_menu_items = [
    {
        "title": "Engineering Legals",
        "route": "/engineering_legals_sup",
        "reference_doctype": "Engineering Legals",
        "role": "Supplier",
    },
    {
        "title": "My Engineering Legals",
        "route": "/engineering_legals_list",
        "reference_doctype": "Engineering Legals",
        "role": "Supplier",
    }
]


add_to_apps_screen = [
    {
        "name": app_name,
        "logo": "/assets/engineering/images/is-logo.png",
        "title": app_title,
        "route": app_home,
        "has_permission": "engineering.engineering.utils.check_app_permission",
    }
]

# Asset Categories (Dozer, ADT, RDT, Excavator, LDV) are not a fixture: they
# need company-specific accounts. They are created against the site's default
# company by engineering.setup.asset_categories instead.
after_install = "engineering.setup.asset_categories.ensure_asset_categories"
after_migrate = [
    "engineering.setup.asset_categories.ensure_asset_categories",
    "engineering.controllers.bell_shift_schedule.sync_shift_jobs",
]

fixtures = [
    {"dt": "Role", "filters": [["name", "in", ["Engineering Manager", "Engineering User", "Information Officer", "Mechanic", "Engineering Foreman", "Engineering Plant Manager", "Parts Driver", "Engineering Area Manager"]]]},
    {"dt": "Custom DocPerm", "filters": [["role", "in", ["Engineering Manager", "Engineering User", "Information Officer", "Mechanic", "Engineering Foreman", "Engineering Plant Manager", "Parts Driver", "Engineering Area Manager"]]]},
    {"dt": "Custom Field", "filters": [
        ["name", "in", [
            "Asset Movement-custom_qoute_number",
            "Asset Movement-custom_qoute_amountexcl",
            "Asset Movement-custom_invoice_number",
            "Asset Movement-custom_invoice_amount_excl",
            "Asset Category-custom_include_in_mos_report",
            "Asset Category-custom_mos_report_label",
            "Asset Category-custom_mos_report_order",
        ]]
    ]},
    {"dt": "Service Interval", "filters": [["name", "in", ["250 Hours", "500 Hours", "750 Hours", "1000 Hours", "2000 Hours"]]]},
    {"dt": "Employee Induction", "filters": [["name", "in", [
        "Drivers Licence - Code B",
        "Drivers Licence - Code EB",
        "Drivers Licence - Code C",
        "Drivers Licence - Code EC",
        "Drivers Licence - Code C1",
        "Drivers Licence - Code EC1",
    ]]]},
    {"dt": "Employee File Record", "filters": [["name", "in", ["Company Vehicle Undertaking"]]]},
]


# ---------------------------------------------------------------------
# Website route rules
# ---------------------------------------------------------------------
website_route_rules = [
    {"from_route": "/engineering_legals_sup", "to_route": "engineering_legals_sup"},
    {"from_route": "/engineering_legals_list", "to_route": "engineering_legals_list"},
]


app_include_css = [
    "/assets/engineering/css/engineering.css"
]

# Work around Frappe v16.50.0 Report View export bug (with_link_titles) - TEMPORARY, REMOVE ONCE RESOLVED UPSTREAM
# TESTING ON NEW 16.52.0 Release, Add Chore - Cleanup if works
#override_whitelisted_methods = {
#    "frappe.desk.reportview.export_query": "engineering.overrides.reportview.export_query",
#}

# Breakdown History global public List View
doctype_list_js = {
    "Breakdown History": "public/js/breakdown_history_list.js",
}

# ---------------------------------------------------------------------
# Scheduled jobs
# ---------------------------------------------------------------------
scheduler_events = {
    "hourly": [
        "engineering.controllers.notifications.send_open_breakdowns_digest_hourly_gate",
        "engineering.engineering.doctype.availability_and_utilisation.availability_and_utilisation.run_hourly_gate",
        "engineering.controllers.importer.run_scheduled_wearcheck_sync",
        "engineering.controllers.fleet_card_import.recover_stalled_imports",
        "engineering.controllers.kobelco.run_hourly_sync",
        "engineering.controllers.mpi.run_hourly_sync",
    ],
    "daily": [
        # Engineering Legals monthly SharePoint folders
        "engineering.controllers.sharepoint_monthly_folders.create_current_month_sharepoint_folders",
        "engineering.controllers.fleet_notifications.send_terminated_driver_alert_gate",
        "engineering.controllers.fleet_notifications.send_temporary_loan_digest_gate",
        "engineering.engineering.doctype.fleet_card.fleet_card.refresh_all_statuses",
    ],
    "weekly": [
        "engineering.controllers.fleet_notifications.send_weekly_fleet_digest_gate",
    ],
    "daily_long": [
        # Retry submitted Engineering Legals that previously failed
        # to sync to SharePoint.
        "engineering.engineering.doctype.engineering_legals.engineering_legals.queue_unsynced_engineering_legals",
    ],
    "cron": {
        # Shift jobs are registered from API Bell Settings child-table times.
        # Fault Codes runs independently at :45, retaining its interval guard.
        "45 * * * *": [
            "engineering.controllers.bell_additional.run_scheduled_fault_codes",
        ],
        # Quarter past, so the last hour's breakdowns have time to be captured
        # and the run doesn't start with the on-the-hour bench backups. Runs in
        # a few seconds now that (site, report_date, hour_slot) is indexed.
        "15 * * * *": [
            "engineering.engineering.doctype.hourly_downtime_summary.hourly_downtime_summary.create_all_hourly_downtime_summaries",
        ],
        "0 6 * * *": [
            "engineering.api.deviation_email.send_open_deviation_emails",
            "engineering.engineering.report.down_time.down_time.send_daily_downtime_night_shift",
            "engineering.engineering.report.down_time.down_time.send_full_daily_downtime_summary",
        ],
        "0 18 * * *": [
            "engineering.engineering.report.down_time.down_time.send_daily_downtime_day_shift"
        ],
        # ==========================================================
        # OPEN BREAKDOWN DIGEST + A&U DAILY RUN
        # Weekdays: 06:00 and 18:00
        # Weekends: 06:00 and 15:00
        # ==========================================================
        "0 6,18 * * 1-5": [
            "engineering.controllers.notifications.send_open_breakdowns_digest"
        ],
        "0 6,15 * * 0,6": [
            "engineering.controllers.notifications.send_open_breakdowns_digest"
        ],
        "5 0 * * *": [
            "engineering.engineering.doctype.availability_and_utilisation.availability_and_utilisation.run_daily",
            "is_production.production.doctype.monthly_production_planning.monthly_production_planning.queue_daily_mpp_machine_refresh",
        ],
        # ==========================================================
        # SERVICE SCHEDULE DAILY UPDATE (Runs at 01:00)
        # ==========================================================
        "0 1 * * *": [
            "engineering.engineering.doctype.service_schedule.service_schedule.queue_service_schedule_update"
        ],
        "15 3 * * *": [
            "engineering.controllers.sharepoint_monthly_frequency.run_current_month_frequency_sync"
        ],
    },
}

# ---------------------------------------------------------------------
# DocType event hooks
# ---------------------------------------------------------------------
doc_events = {
    "DocShare": {
        "validate": "engineering.controllers.engineering_legals_attachments.validate_legals_supplier_share",
    },
    "Scheduled Job Log": {
        "on_change": "engineering.controllers.kobelco.sanitize_scheduled_job_log",
    },
    "Asset Movement": {
        "on_submit": "engineering.engineering.doctype.vehicle_licence.vehicle_licence.sync_location_from_asset_movement",
        "on_cancel": "engineering.engineering.doctype.vehicle_licence.vehicle_licence.sync_location_from_asset_movement",
    },
}


# Engineering Legals supplier permission enforcement.
has_permission = {
    "Engineering Legals": (
        "engineering.engineering.doctype.engineering_legals."
        "engineering_legals.supplier_has_permission"
    ),
    "Engineering Legals supplier Portal Draft": (
        "engineering.engineering.doctype."
        "engineering_legals_supplier_portal_draft."
        "engineering_legals_supplier_portal_draft."
        "supplier_has_permission"
    ),
    "File": (
        "engineering.controllers.engineering_legals_attachments."
        "supplier_file_has_permission"
    ),
}

permission_query_conditions = {
    "Engineering Legals": (
        "engineering.engineering.doctype.engineering_legals."
        "engineering_legals.supplier_permission_query_conditions"
    ),
    "Engineering Legals supplier Portal Draft": (
        "engineering.engineering.doctype."
        "engineering_legals_supplier_portal_draft."
        "engineering_legals_supplier_portal_draft."
        "supplier_permission_query_conditions"
    ),
    "File": (
        "engineering.controllers.engineering_legals_attachments."
        "supplier_file_permission_query_conditions"
    ),
}



# Protect native private downloads without replacing File.
extend_doctype_class = {
    "File": [
        "engineering.controllers.engineering_legals_attachments."
        "EngineeringLegalsFileMixin"
    ],
}
