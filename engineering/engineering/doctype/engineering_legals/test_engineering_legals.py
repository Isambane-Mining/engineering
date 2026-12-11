from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
import frappe

from engineering.engineering.doctype.engineering_legals.engineering_legals import (
    EngineeringLegals,
)


class TestEngineeringLegals(TestCase):
    def setUp(self):
        loader = patch("engineering.controllers.engineering_legals_rules.load_configuration", return_value=None)
        loader.start()
        self.addCleanup(loader.stop)

    def _doc(self, section):
        return SimpleNamespace(
            sections=section,
            site="Koppie",
            fleet_number="TEST-ASSET",
            attach_paper="/private/files/test.pdf",
            start_date="2026-10-01",
            expiry_date=None,
            vehicle_type=None,
            lifting_type=None,
            brake_wear_type=None,
            hsec_send=0,
            hsec_qualification_id_external=None,
        )

    def test_saved_in_month_sections_do_not_require_expiry(self):
        # Isolate attachment validation for business-rule tests.
        from unittest.mock import patch as attachment_patch
        attachment_validator = attachment_patch(
            "engineering.controllers.engineering_legals_attachments.validate_private_attachment",
            autospec=True,
        )
        attachment_validator.start()
        self.addCleanup(attachment_validator.stop)

        for section in (
            "Equipment Technical Information",
            "Maintenance Inspections",
            "PDS Installation",
        ):
            doc = self._doc(section)
            with patch(
                "engineering.engineering.doctype.engineering_legals.engineering_legals.frappe.throw",
                side_effect=ValueError,
            ):
                EngineeringLegals.validate(doc)
            self.assertIsNone(doc.expiry_date)

    def test_unknown_section_still_rejected(self):
        # Isolate attachment validation for business-rule tests.
        from unittest.mock import patch as attachment_patch
        attachment_validator = attachment_patch(
            "engineering.controllers.engineering_legals_attachments.validate_private_attachment",
            autospec=True,
        )
        attachment_validator.start()
        self.addCleanup(attachment_validator.stop)

        doc = self._doc("Definitely Unknown Section")

        with self.assertRaises(frappe.ValidationError):
            EngineeringLegals.validate(doc)
