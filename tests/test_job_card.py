"""Job card hours, without a bench: a stand-in frappe module replaces the real one."""

import importlib
import sys
import types
import unittest
from datetime import datetime, time
from unittest.mock import MagicMock, patch

stand_in = types.ModuleType("frappe")
model = types.ModuleType("frappe.model")
document = types.ModuleType("frappe.model.document")
document.Document = object
utils = types.ModuleType("frappe.utils")
utils.get_datetime = lambda value: datetime.fromisoformat(str(value))
utils.get_time = lambda value: time.fromisoformat(str(value))

with patch.dict(
	sys.modules,
	{"frappe": stand_in, "frappe.model": model, "frappe.model.document": document, "frappe.utils": utils},
):
	job_card = importlib.import_module(
		"engineering.engineering.doctype.isambane_opencast_mining_job_card.isambane_opencast_mining_job_card"
	)


class JobCardHoursTest(unittest.TestCase):
	def test_downtime_is_end_minus_start(self):
		self.assertEqual(job_card.hours_between("2026-10-12 23:02:00", "2026-10-13 00:15:00"), 1.22)
		self.assertEqual(job_card.hours_between("2026-10-13 08:00:00", "2026-10-13 07:00:00"), 0)
		self.assertEqual(job_card.hours_between("2026-10-13 08:00:00", None), 0)

	def test_labour_hours_run_past_midnight(self):
		self.assertEqual(job_card.shift_hours("07:00:00", "15:30:00"), 8.5)
		self.assertEqual(job_card.shift_hours("22:00:00", "02:00:00"), 4)
		self.assertEqual(job_card.shift_hours("", "02:00:00"), 0)


class TicketCloserTest(unittest.TestCase):
	def close(self, fault_code="100.1", end_time="2026-12-21 16:00:00", before_end=None, new=False):
		doc = MagicMock(fault_code=fault_code, end_time=end_time)
		doc.get_doc_before_save.return_value = None if new else MagicMock(end_time=before_end)
		machine_report = types.ModuleType("machine_report")
		machine_report.TICKET_CLOSED_COMMENT = "Fault ticket closed"
		with patch.dict(
			sys.modules, {"engineering.engineering.report.machine_report.machine_report": machine_report}
		):
			job_card.IsambaneOpencastMiningJobCard.on_update(doc)
		return doc.add_comment

	def test_filling_in_the_end_time_closes_a_fault_ticket(self):
		self.close().assert_called_once_with("Info", "Fault ticket closed")
		self.close(new=True).assert_called_once()
		# Already closed, not closed, or not a fault ticket.
		self.close(before_end="2026-12-21 15:00:00").assert_not_called()
		self.close(end_time=None).assert_not_called()
		self.close(fault_code="").assert_not_called()


if __name__ == "__main__":
	unittest.main()
