"""Fault tickets outside the reports: who closed a ticket, and the fault messages.

Messages go to the recipients in Risk Alert Recipients, per site. Email only for now:
WhatsApp numbers get nothing until frappe_whatsapp is set up (Send WhatsApp stays off).
- The shift summary, at the start of each shift: Site Condition Monitoring's summary and its top
  unattended High and Critical faults (no ticket, or an open one), with who has seen them.
- A critical alert as soon as a Critical fault code comes in unattended, once until it
  is settled. Not for oil results or Pre-Use deviations, which have their own emails
  (controllers/notifications.py, api/deviation_email.py).
Each email is a Communication on the site's Location or the machine's Asset, so it shows
on that record's timeline and the critical alert can tell it was sent already.

The functions under "Rules" make no database calls, so the tests run without a bench.
"""

from html import escape
from urllib.parse import quote, urlencode

import frappe
from frappe.core.doctype.communication.email import make
from frappe.utils import get_url, now_datetime

from engineering.controllers.asset_site_history import SHIFT_STARTS, _system
from engineering.engineering.report.machine_condition_monitoring import machine_condition_monitoring as report
from engineering.engineering.report.site_condition_monitoring import site_condition_monitoring as risk

SETTINGS = "Risk Alert Recipients"
# The shift list shows the top faults only; the rest are a link away in Site Condition Monitoring.
SHIFT_LIST_SIZE = 10


def record_ticket_closer(doc, method=None):
	"""Mechanical Service Report on_update: an MSR opened from a fault card is that fault's ticket;
	when it closes, a comment on its timeline records who closed it."""
	if doc.fault_code and doc.status == "Closed" and doc.has_value_changed("status"):
		doc.add_comment("Info", report.TICKET_CLOSED_COMMENT)


def queue_critical_alert(doc, method=None):
	"""Bell Equipment Fault Codes after_insert: check a Critical fault once the import commits."""
	if (
		doc.record_type != "Fault Event"
		or report.normalize_bell_severity(doc.severity) != "Critical"
		or not doc.asset
		or not frappe.db.get_single_value(SETTINGS, "send_email")
	):
		return
	fault_code = str(doc.fault_code or "").strip()
	frappe.enqueue(
		send_critical_alert,
		asset=doc.asset,
		fault_code=fault_code,
		job_id=f"critical-fault-alert::{doc.asset}::{fault_code}",
		deduplicate=True,
		enqueue_after_commit=True,
	)


def send_critical_alert(asset, fault_code):
	site = frappe.db.get_value("Asset", asset, "location")
	recipients = pick_emails(frappe.get_single(SETTINGS).recipients, site)
	if not recipients:
		return
	filters = report.clean_filters({"asset": asset})
	tickets = report.get_tickets(asset)
	rows = report.attach_tickets(
		report.build_rows(report.fetch_machine_data(filters), filters),
		tickets,
		report.get_ticket_closers(tickets),
	)
	report.attach_dismissals(rows, report.get_dismissals([asset]).get(asset, {}))
	fault = next(
		(
			row
			for row in rows
			if row.get("fault_code") == fault_code
			and row["severity"] == "Critical"
			and report.is_unattended(row)
		),
		None,
	)
	if not fault or frappe.db.exists(
		"Communication",
		{
			"reference_doctype": "Asset",
			"reference_name": asset,
			"subject": ["like", f"%[{fault_code}]%"],
			"creation": [">=", fault["fault_since"]],
		},
	):
		return
	report.attach_seen([fault], report.get_views([asset], fault["fault_since"]).get(asset, []))
	machine = {"asset": asset, "label": frappe.db.get_value("Asset", asset, "asset_name") or asset}
	link = get_url(risk.machine_url(asset, {**filters, "iot_faults": report.DEFAULT_IOT_FILTER}))
	make(
		doctype="Asset",
		name=asset,
		subject=f"Critical fault on {asset}: [{fault_code}] {fault['indicator']}",
		content=fault_list_html(
			f"Critical fault on {asset} ({site})", [(machine, fault)], get_url(), {asset: link}
		),
		recipients=recipients,
		send_email=True,
	)


def send_shift_fault_lists():
	"""Hourly at :05: the Site Condition Monitoring summary for each site whose shift started this hour."""
	settings = frappe.get_single(SETTINGS)
	if not settings.send_email:
		return
	hour = now_datetime().hour
	for site in sorted({row.site for row in settings.recipients}):
		shift_system = frappe.db.get_value(
			"Monthly Production Planning",
			{"location": site},
			"shift_system",
			order_by="prod_month_end_date desc",
		)
		if hour in shift_start_hours(shift_system):
			send_shift_fault_list(site, pick_emails(settings.recipients, site))


def send_shift_fault_list(site, recipients):
	"""Site Condition Monitoring's summary and its top unattended faults, sent every shift, also
	when there are none."""
	if not recipients:
		return
	filters = risk.clean_filters({"site": site})
	result = risk.rank_site(filters)
	items = unattended_faults(result["machines"])
	shown = items[:SHIFT_LIST_SIZE]
	links = {machine["asset"]: get_url(risk.machine_url(machine["asset"], filters)) for machine, _ in shown}
	top_risk = get_url(
		"/app/query-report/{0}?{1}".format(quote("Site Condition Monitoring"), urlencode({"site": site}))
	)
	totals = result["totals"]
	make(
		doctype="Location",
		name=site,
		subject=f"Site Condition Monitoring at {site}: {totals['critical']} critical and "
		f"{totals['high']} high machines, {len(items)} unattended faults",
		content=shift_summary_html(
			site, risk.build_summary(result), shown, len(items), get_url(), links, top_risk
		),
		recipients=recipients,
		send_email=True,
	)


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------


def pick_emails(rows, site):
	"""Emails of the site's rows: each gets the shift summary and the Critical alerts."""
	return sorted({row.email for row in rows if row.site == site and row.email})


def shift_start_hours(shift_system):
	"""Hours the site's shifts start; unknown systems count as 3x8, like the A&U engines."""
	return sorted(
		{start.hour for (system, _shift), start in SHIFT_STARTS.items() if system == _system(shift_system)}
	)


def unattended_faults(machines):
	"""[(machine, fault)] of the unattended High and Critical faults: Critical first, then in the
	machines' ranking order."""
	items = [
		(machine, fault) for machine in machines for fault in machine["faults"] if report.is_unattended(fault)
	]
	return sorted(items, key=lambda item: -report.SEVERITY_RANK[item[1]["severity"]])


def shift_summary_html(site, summary, items, total, base_url, machine_links, top_risk_url):
	"""The shift email: Site Condition Monitoring's summary cards as one table row, the top unattended
	faults (of total), and a link to the report."""
	cards = "".join(
		f"<td>{escape(str(card['label']))}<br><b>{escape(str(card['value']))}</b></td>" for card in summary
	)
	faults = (
		fault_list_html(
			f"Top {len(items)} of {total} unattended High and Critical faults", items, base_url, machine_links
		)
		if items
		else "<p>No unattended High or Critical faults.</p>"
	)
	return (
		f"<p><b>Site Condition Monitoring at {escape(site)}</b></p>"
		f'<table border="1" cellpadding="6"><tr>{cards}</tr></table>{faults}'
		f'<p><a href="{escape(top_risk_url)}">Open Site Condition Monitoring for {escape(site)}</a></p>'
	)


def fault_list_html(title, items, base_url, machine_links):
	"""One table row per fault, with links back to the desk."""

	def when(value):
		at = report._datetime(value)
		return at.strftime("%d %b %H:%M") if at else ""

	def ticket(fault):
		if not fault.get("ticket"):
			return "No ticket"
		opened = f"open since {when(fault.get('ticket_opened_at'))}"
		if fault.get("ticket_opened_by"):
			opened += f" ({fault['ticket_opened_by']})"
		return f'<a href="{escape(base_url + fault["ticket_url"])}">{escape(fault["ticket"])}</a> {escape(opened)}'

	def seen(fault):
		views = fault.get("seen_by") or []
		return ", ".join(f"{view['by']} {when(view['at'])}" for view in views) or "Not seen yet"

	def machine_cell(machine):
		link = f'<a href="{escape(machine_links[machine["asset"]])}">{escape(machine["asset"])}</a>'
		label = machine.get("label")
		return f"{link}<br>{escape(label)}" if label and label != machine["asset"] else link

	rows = "".join(
		"<tr>"
		f"<td>{machine_cell(machine)}</td>"
		f"<td>{escape(fault['indicator'])}<br>{escape(fault.get('detail') or '')}</td>"
		f"<td>{escape(fault['severity'])}</td>"
		f"<td>{ticket(fault)}</td>"
		f"<td>{escape(seen(fault))}</td>"
		"</tr>"
		for machine, fault in items
	)
	head = "".join(f"<th>{label}</th>" for label in ("Machine", "Fault", "Severity", "Ticket", "Seen by"))
	return f'<p><b>{escape(title)}</b></p><table border="1" cellpadding="6"><tr>{head}</tr>{rows}</table>'
