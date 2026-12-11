import re
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from jinja2 import Environment

from engineering.templates.pages import engineering_legals_sup as portal


class PortalRedirect(Exception):
    pass


class PortalPermissionError(Exception):
    pass


class TestEngineeringLegalsPortalCSRF(unittest.TestCase):

    def setUp(self):
        self.frappe = MagicMock()

        self.frappe.session.user = "supplier@example.invalid"
        self.frappe.request.method = "GET"
        self.frappe.form_dict = {}

        self.frappe.get_roles.return_value = ["Supplier"]

        self.frappe.Redirect = PortalRedirect
        self.frappe.PermissionError = PortalPermissionError

        self.frappe.throw.side_effect = PortalPermissionError

        self.frappe.sessions.get_csrf_token.return_value = (
            "native-test-token"
        )

        self.context = SimpleNamespace()

        self.patches = patch.multiple(
            portal,
            frappe=self.frappe,
            _=lambda message: message,
            _get_sections_options=MagicMock(return_value=[]),
            _get_asset_options=MagicMock(return_value=[]),
            supplier_sites=MagicMock(return_value=[]),
            _get_editable_draft=MagicMock(return_value=None),
            _handle_post=MagicMock(),
        )

        self.patches.start()
        self.addCleanup(self.patches.stop)

    def test_supplier_get_initializes_native_csrf(self):
        portal.get_context(self.context)

        self.frappe.sessions.get_csrf_token.assert_called_once_with()

        self.assertEqual(
            self.context.legals_csrf_token,
            "native-test-token",
        )

        self.assertEqual(self.context.no_cache, 1)

    def test_guest_is_redirected_before_token_generation(self):
        self.frappe.session.user = "Guest"

        with self.assertRaises(PortalRedirect):
            portal.get_context(self.context)

        self.frappe.sessions.get_csrf_token.assert_not_called()

    def test_non_supplier_is_denied_before_token_generation(self):
        self.frappe.get_roles.return_value = ["Engineering User"]

        with self.assertRaises(PortalPermissionError):
            portal.get_context(self.context)

        self.frappe.sessions.get_csrf_token.assert_not_called()

    def test_successful_post_preserves_existing_redirect(self):
        self.frappe.request.method = "POST"
        portal._handle_post.side_effect = PortalRedirect

        with self.assertRaises(PortalRedirect):
            portal.get_context(self.context)

        portal._handle_post.assert_called_once_with(self.context)

        self.frappe.sessions.get_csrf_token.assert_not_called()

    def test_template_renders_controller_token(self):
        template_path = (
            Path(__file__).resolve().parents[1]
            / "engineering/templates/pages/engineering_legals_sup.html"
        )

        source = template_path.read_text()

        match = re.search(
            r'<input\b[^>]*\bname="csrf_token"[^>]*>',
            source,
        )

        self.assertIsNotNone(match)

        rendered = Environment(autoescape=True).from_string(
            match.group(0)
        ).render(
            legals_csrf_token="native-test-token"
        )

        self.assertIn(
            'value="native-test-token"',
            rendered,
        )

        self.assertNotIn(
            "frappe.session.csrf_token",
            match.group(0),
        )
