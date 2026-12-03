import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from engineering.controllers import (
    auto_failure_classification as worker,
    ai_classification_requests as requests,
    native_failure_classification as native,
    failure_classification_knowledge as knowledge,
)


class TestNativeClassificationWorker(unittest.TestCase):

    def run_worker(
        self,
        classification="Braking System",
        method="Native Frappe LLM",
        enabled=True,
        permitted=True,
        correct_identity=True,
        generic=False,
        error=None,
    ):
        user = "operator@example.test"
        request_id = "NATIVE-TEST-001"

        settings = MagicMock()
        settings.enabled = 1
        settings.connection_method = method
        settings.ollama_endpoint = None
        settings.preferred_model = None
        settings.request_timeout = 45
        settings.allowed_classifications = [
            SimpleNamespace(
                failure_classification="Braking System"
            )
        ]
        settings.get.side_effect = (
            lambda key: {"flow_model": "Local Test Model"}.get(key)
        )

        pending = {
            "user": user,
            "reason": "PARK BRAKE IS NOT WORKING",
            "status": "Queued",
        }

        with ExitStack() as stack:
            def mock(obj, name, **kwargs):
                return stack.enter_context(
                    patch.object(obj, name, **kwargs)
                )

            mock(requests, "get_request", return_value=pending)
            update = mock(requests, "update_request")
            mock(worker.frappe, "get_single", return_value=settings)
            mock(worker.frappe, "get_all", return_value=["Braking System"])
            mock(worker.frappe, "has_permission", return_value=permitted)

            mock(
                worker.frappe,
                "session",
                new=SimpleNamespace(
                    user=user if correct_identity else "other@example.test"
                ),
            )

            mock(
                worker.frappe,
                "db",
                new=SimpleNamespace(
                    get_value=MagicMock(return_value=enabled)
                ),
            )

            mock(worker.frappe, "logger", return_value=MagicMock())

            mock(
                worker.frappe,
                "throw",
                side_effect=PermissionError("Rejected"),
            )

            mock(
                knowledge,
                "build_classification_messages",
                return_value=None if generic else [
                    {"role": "user", "content": pending["reason"]}
                ],
            )

            call = mock(
                native,
                "request_native_classification",
                return_value={
                    "classification": classification,
                    "model": "qwen3:8b",
                },
                side_effect=error,
            )

            direct = mock(
                worker.urllib.request,
                "build_opener",
            )

            worker._run_classification_job(request_id, user)

            direct.assert_not_called()

        return update.call_args.kwargs, call

    def test_native_success_without_legacy_settings(self):
        result, call = self.run_worker()
        self.assertEqual(result["status"], "Completed")
        self.assertEqual(result["classification"], "Braking System")
        call.assert_called_once()

    def test_native_no_suggestion(self):
        result, call = self.run_worker(classification=None)
        self.assertEqual(result["status"], "No Suggestion")
        call.assert_called_once()

    def test_generic_reason_skips_model(self):
        result, call = self.run_worker(generic=True)
        self.assertEqual(result["status"], "No Suggestion")
        call.assert_not_called()

    def test_disabled_user_rejected(self):
        result, call = self.run_worker(enabled=False)
        self.assertEqual(result["status"], "Failed")
        call.assert_not_called()

    def test_missing_pbm_permission_rejected(self):
        result, call = self.run_worker(permitted=False)
        self.assertEqual(result["status"], "Failed")
        call.assert_not_called()

    def test_identity_mismatch_rejected(self):
        result, call = self.run_worker(correct_identity=False)
        self.assertEqual(result["status"], "Failed")
        call.assert_not_called()

    def test_invalid_connection_method_rejected(self):
        result, call = self.run_worker(method="Unknown")
        self.assertEqual(result["status"], "Failed")
        call.assert_not_called()

    def test_model_permission_denial_no_fallback(self):
        result, call = self.run_worker(
            error=PermissionError("Model access denied")
        )
        self.assertEqual(result["status"], "Failed")
        call.assert_called_once()

    def test_model_timeout_no_fallback(self):
        result, call = self.run_worker(
            error=TimeoutError("Simulated timeout")
        )
        self.assertEqual(result["status"], "Failed")
        call.assert_called_once()


if __name__ == "__main__":
    unittest.main()
