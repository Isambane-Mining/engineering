import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from frappe.flow.lib import model as flow

from engineering.engineering.doctype.ai_failure_classification_settings import (
    ai_failure_classification_settings as settings,
)


class TestNativeModelSecurity(unittest.TestCase):

    def validate(
        self,
        enabled=True,
        embedding=False,
        provider="ollama_chat",
        model="ollama_chat/qwen3:8b",
        endpoint="http://127.0.0.1:11434",
        api_key=None,
        error=None,
    ):
        config = {
            "model": model,
            "api_base": endpoint,
            "api_key": api_key,
        }

        document = SimpleNamespace(
            enabled=enabled,
            embedding=embedding,
            provider=provider,
        )

        with (
            patch.object(
                flow,
                "model_config",
                return_value=config,
                side_effect=error,
            ) as model_config,
            patch.object(
                settings.frappe,
                "get_doc",
                return_value=document,
            ),
            patch.object(
                settings.frappe,
                "throw",
                side_effect=ValueError("Rejected configuration"),
            ),
        ):
            result = settings.validate_native_flow_model(
                "Local Test Model"
            )

            model_config.assert_called_once_with(
                "Local Test Model"
            )

            return result

    def test_valid_local_model(self):
        result = self.validate()
        self.assertEqual(
            result["model"],
            "ollama_chat/qwen3:8b",
        )

    def test_disabled_model_rejected(self):
        with self.assertRaises(ValueError):
            self.validate(enabled=False)

    def test_embedding_model_rejected(self):
        with self.assertRaises(ValueError):
            self.validate(embedding=True)

    def test_external_provider_rejected(self):
        with self.assertRaises(ValueError):
            self.validate(provider="openai")

    def test_invalid_model_prefix_rejected(self):
        with self.assertRaises(ValueError):
            self.validate(model="openai/test")

    def test_empty_model_rejected(self):
        with self.assertRaises(ValueError):
            self.validate(model="ollama_chat/")

    def test_external_endpoint_rejected(self):
        with self.assertRaises(ValueError):
            self.validate(
                endpoint="http://example.com:11434"
            )

    def test_api_key_rejected(self):
        with self.assertRaises(ValueError):
            self.validate(api_key="test-key")

    def test_permission_denial_propagates(self):
        with self.assertRaises(PermissionError):
            self.validate(
                error=PermissionError("Access denied")
            )

    def test_unsafe_endpoints_rejected(self):
        endpoints = [
            "https://127.0.0.1:11434",
            "http://192.168.1.10:11434",
            "http://127.0.0.1",
            "http://user:pass@localhost:11434",
            "http://localhost:11434/api/chat",
            "http://localhost:11434?test=1",
            "http://localhost:11434#fragment",
        ]

        with patch.object(
            settings.frappe,
            "throw",
            side_effect=ValueError("Invalid endpoint"),
        ):
            for endpoint in endpoints:
                with self.subTest(endpoint=endpoint):
                    with self.assertRaises(ValueError):
                        settings.validate_ollama_endpoint(
                            endpoint
                        )

    def test_valid_local_endpoints(self):
        for endpoint in (
            "http://127.0.0.1:11434",
            "http://localhost:11434",
        ):
            with self.subTest(endpoint=endpoint):
                self.assertEqual(
                    settings.validate_ollama_endpoint(endpoint),
                    endpoint,
                )


if __name__ == "__main__":
    unittest.main()
