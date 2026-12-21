# Copyright (c) 2026, BuFf0k and contributors
# For license information, please see license.txt

from datetime import datetime, timedelta

from frappe.model.document import Document
from frappe.utils import get_datetime, get_time


class IsambaneOpencastMiningJobCard(Document):
	def validate(self):
		self.total_downtime_hrs = hours_between(self.start_time, self.end_time)
		for row in self.labour:
			row.hours = shift_hours(row.start, row.finish)

	def on_update(self):
		# A fault ticket closes when its end time is filled in; the comment's author is who closed it.
		from engineering.engineering.report.machine_report.machine_report import TICKET_CLOSED_COMMENT

		before = self.get_doc_before_save()
		if self.fault_code and self.end_time and not (before and before.end_time):
			self.add_comment("Info", TICKET_CLOSED_COMMENT)


def hours_between(start, end):
	"""Hours from start to end, rounded to 2 decimals; 0 when either is missing or end isn't later."""
	if not (start and end):
		return 0
	seconds = (get_datetime(end) - get_datetime(start)).total_seconds()
	return round(seconds / 3600, 2) if seconds > 0 else 0


def shift_hours(start, finish):
	"""Hours worked between two times of day; a finish before the start runs past midnight."""
	if not (start and finish):
		return 0
	day = datetime(2000, 1, 1)
	begin = datetime.combine(day, get_time(start))
	end = datetime.combine(day, get_time(finish))
	if end < begin:
		end += timedelta(days=1)
	return round((end - begin).total_seconds() / 3600, 2)
