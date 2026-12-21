import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, getdate

SETTINGS = "Site Dashboard Settings"
MPP = "Monthly Production Planning"


class SiteDashboardSettings(Document):
    def validate(self):
        if self.site:
            check_site_access(self.site)
        if not cint(self.override_dates):
            self.from_date = self.to_date = None
        elif not self.from_date or not self.to_date:
            frappe.throw(_("Enter both dates to override the current MPP period."))
        elif getdate(self.from_date) > getdate(self.to_date):
            frappe.throw(_("From Date must be on or before To Date."))


def check_site_access(site):
    if not frappe.get_list("Location", filters={"name": site}, pluck="name", limit=1):
        frappe.throw(_("The dashboard site is unavailable or you do not have access to it."), frappe.PermissionError)


def covering_plan(site, day):
    if not frappe.db.exists("DocType", MPP) or not frappe.has_permission(MPP, "read"):
        return None
    plans = frappe.get_list(
        MPP,
        filters={
            "location": site,
            "prod_month_start_date": ["<=", day],
            "prod_month_end_date": [">=", day],
            "docstatus": ["<", 2],
        },
        fields=["prod_month_start_date", "prod_month_end_date", "target_bcm_day",
                "monthly_target_bcm", "month_forecated_bcm", "mtd_bcm_hour", "target_bcm_hour"],
        order_by="modified desc, name desc",
        limit=1,
    )
    return plans[0] if plans else None


@frappe.whitelist()
def get_current_period(site):
    if not frappe.has_permission(SETTINGS, "read"):
        frappe.throw(_("You do not have access to Site Dashboard Settings."), frappe.PermissionError)
    if not site:
        return None
    check_site_access(site)
    plan = covering_plan(site, getdate())
    if plan:
        return {"from_date": plan["prod_month_start_date"], "to_date": plan["prod_month_end_date"]}
    return None
