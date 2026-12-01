import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

import httpx
import litellm

from engineering.controllers import native_failure_classification as native

from engineering.engineering.doctype.ai_failure_classification_settings import (
    ai_failure_classification_settings as settings,
)


class TestSettingsAuthorization(unittest.TestCase):

    def validate(
        self,
        method="Direct Ollama",
        previous_method="Direct Ollama",
        model=None,
        previous_model=None,
        authorized=True,
        endpoint="http://127.0.0.1:11434",
        preferred_model="qwen3:8b",
    ):
        doc = MagicMock()
        doc.ollama_endpoint = endpoint
        doc.preferred_model = preferred_model
        doc.request_timeout = 45
        doc.allowed_classifications = []

        doc.get.side_effect = {
            "connection_method": method,
            "flow_model": model,
        }.get

        doc.get_doc_before_save.return_value = {
            "connection_method": previous_method,
            "flow_model": previous_model,
        }

        with (
            patch.object(
                settings.frappe,
                "only_for",
                side_effect=None if authorized else PermissionError("Denied"),
            ) as authorize,
            patch.object(
                settings,
                "validate_native_flow_model",
            ) as validate_model,
        ):
            settings.AIFailureClassificationSettings.validate(doc)

        return doc, authorize, validate_model

    def test_legacy_blank_connection_defaults_to_direct(self):
        doc, authorize, validate_model = self.validate(
            method=None,
            previous_method=None,
        )
        self.assertEqual(doc.connection_method, "Direct Ollama")
        authorize.assert_not_called()
        validate_model.assert_not_called()

    def test_unchanged_direct_settings_allowed(self):
        doc, authorize, validate_model = self.validate(
            authorized=False
        )
        self.assertEqual(doc.connection_method, "Direct Ollama")
        authorize.assert_not_called()

    def test_unauthorized_connection_change_rejected(self):
        with self.assertRaises(PermissionError):
            self.validate(
                method="Native Frappe LLM",
                model="Local Test Model",
                authorized=False,
            )

    def test_unauthorized_model_change_rejected(self):
        with self.assertRaises(PermissionError):
            self.validate(
                method="Native Frappe LLM",
                previous_method="Native Frappe LLM",
                model="New Model",
                previous_model="Old Model",
                authorized=False,
            )

    def test_authorized_native_without_legacy_fields(self):
        doc, authorize, validate_model = self.validate(
            method="Native Frappe LLM",
            model="Local Test Model",
            endpoint=None,
            preferred_model=None,
        )

        authorize.assert_called_once_with("System Manager")
        validate_model.assert_called_once_with("Local Test Model")
        self.assertEqual(doc.connection_method, "Native Frappe LLM")

    def test_unchanged_native_settings_allowed(self):
        doc, authorize, validate_model = self.validate(
            method="Native Frappe LLM",
            previous_method="Native Frappe LLM",
            model="Local Test Model",
            previous_model="Local Test Model",
            authorized=False,
            endpoint=None,
            preferred_model=None,
        )

        authorize.assert_not_called()
        validate_model.assert_not_called()


class TestNativeHTTPRestrictions(unittest.TestCase):

    def test_http_security_controls(self):
        config = {
            "model": "ollama_chat/qwen3:8b",
            "api_base": "http://127.0.0.1:11434",
        }

        schema = {
            "properties": {
                "classification": {
                    "enum": ["Braking System", None],
                }
            }
        }

        response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason="stop",
                    message=SimpleNamespace(
                        content="{\"classification\": null}"
                    ),
                )
            ]
        )

        with (
            patch.object(
                native,
                "validate_native_flow_model",
                return_value=config,
            ),
            patch.object(
                litellm,
                "completion",
                return_value=response,
            ),
            patch.object(
                httpx,
                "Client",
                wraps=httpx.Client,
            ) as client,
        ):
            native.request_native_classification(
                model_name="Local Test Model",
                messages=[],
                schema=schema,
                timeout=45,
            )

            arguments = client.call_args.kwargs

            self.assertFalse(arguments["trust_env"])
            self.assertFalse(arguments["follow_redirects"])

            guard = arguments["event_hooks"]["request"][0]

            guard(
                httpx.Request(
                    "POST",
                    "http://127.0.0.1:11434/api/chat",
                )
            )

            invalid_requests = [
                ("GET", "http://127.0.0.1:11434/api/chat"),
                ("POST", "http://example.com/api/chat"),
                ("POST", "http://127.0.0.1:8080/api/chat"),
                ("POST", "http://127.0.0.1:11434/api/tags"),
                ("POST", "http://127.0.0.1:11434/api/chat?test=1"),
            ]

            for method, url in invalid_requests:
                with self.subTest(method=method, url=url):
                    with self.assertRaises(RuntimeError):
                        guard(httpx.Request(method, url))


if __name__ == "__main__":
    unittest.main()
