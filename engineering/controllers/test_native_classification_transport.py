import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import litellm

from engineering.controllers import (
    native_failure_classification as native,
    failure_classification_knowledge as knowledge,
)


class TestNativeClassificationTransport(unittest.TestCase):

    def setUp(self):
        self.schema = {
            "type": "object",
            "properties": {
                "classification": {
                    "type": ["string", "null"],
                    "enum": ["Braking System", None],
                }
            },
            "required": ["classification"],
            "additionalProperties": False,
        }

        self.config = {
            "model": "ollama_chat/qwen3:8b",
            "api_base": "http://127.0.0.1:11434",
        }

    def request(self, content, finish_reason="stop"):
        response = SimpleNamespace(
            choices=[
                SimpleNamespace(
                    finish_reason=finish_reason,
                    message=SimpleNamespace(content=content),
                )
            ]
        )

        with (
            patch.object(
                native,
                "validate_native_flow_model",
                return_value=self.config,
            ),
            patch.object(
                litellm,
                "completion",
                return_value=response,
            ) as completion,
        ):
            result = native.request_native_classification(
                model_name="Local Test Model",
                messages=[
                    {"role": "user", "content": "PARK BRAKE BROKEN"}
                ],
                schema=self.schema,
                timeout=45,
            )

            completion.assert_called_once()

            arguments = completion.call_args.kwargs

            self.assertEqual(arguments["num_retries"], 0)
            self.assertEqual(arguments["temperature"], 0)
            self.assertEqual(arguments["timeout"], 45)
            self.assertEqual(arguments["api_base"], self.config["api_base"])

            self.assertEqual(
                arguments["response_format"]["json_schema"]["schema"],
                self.schema,
            )

            return result

    def test_valid_classification(self):
        result = self.request(
            json.dumps({"classification": "Braking System"})
        )
        self.assertEqual(result["classification"], "Braking System")
        self.assertEqual(result["model"], "qwen3:8b")

    def test_null_classification(self):
        result = self.request(
            json.dumps({"classification": None})
        )
        self.assertIsNone(result["classification"])

    def test_invalid_json_rejected(self):
        with self.assertRaises(ValueError):
            self.request("Invalid JSON")

    def test_unknown_classification_rejected(self):
        with self.assertRaises(ValueError):
            self.request(
                json.dumps({"classification": "Unknown System"})
            )

    def test_extra_fields_rejected(self):
        with self.assertRaises(ValueError):
            self.request(
                json.dumps({
                    "classification": "Braking System",
                    "extra": "Unexpected",
                })
            )

    def test_invalid_classification_type_rejected(self):
        with self.assertRaises(ValueError):
            self.request(
                json.dumps({"classification": 123})
            )

    def test_missing_classification_rejected(self):
        with self.assertRaises(ValueError):
            self.request(json.dumps({}))

    def test_incomplete_response_rejected(self):
        with self.assertRaises(ValueError):
            self.request(
                json.dumps({"classification": "Braking System"}),
                finish_reason="length",
            )


class TestClassificationKnowledge(unittest.TestCase):

    def setUp(self):
        self.records = [
            SimpleNamespace(
                name="Braking System",
                description="Park brake failure",
            ),
            SimpleNamespace(
                name="Electrical",
                description="Wiring harness damaged",
            ),
            SimpleNamespace(
                name="Hydraulic",
                description="Stick cylinder leaking",
            ),
        ]

        self.allowed = [
            "Braking System",
            "Electrical",
            "Hydraulic",
        ]

    def test_relevant_brake_example(self):
        with patch.object(
            knowledge.frappe,
            "get_all",
            return_value=self.records,
        ):
            result = knowledge.retrieve_reference_examples(
                "PARK BRAKE IS NOT WORKING",
                self.allowed,
            )

        self.assertTrue(result)
        self.assertEqual(
            result[0]["classification"],
            "Braking System",
        )

    def test_relevant_electrical_example(self):
        with patch.object(
            knowledge.frappe,
            "get_all",
            return_value=self.records,
        ):
            result = knowledge.retrieve_reference_examples(
                "WIRING HARNESS BROKEN",
                self.allowed,
            )

        self.assertTrue(result)
        self.assertEqual(
            result[0]["classification"],
            "Electrical",
        )

    def test_generic_reasons_skip_retrieval(self):
        with patch.object(
            knowledge.frappe,
            "get_all",
        ) as retrieve:
            for reason in (
                "LEAK",
                "PUMP BROKEN",
                "HOSE BURST",
                "MACHINE NOT WORKING",
            ):
                with self.subTest(reason=reason):
                    self.assertIsNone(
                        knowledge.build_classification_messages(
                            reason,
                            self.allowed,
                        )
                    )

            retrieve.assert_not_called()

    def test_prompt_contains_allowed_classifications(self):
        with patch.object(
            knowledge.frappe,
            "get_all",
            return_value=self.records,
        ) as retrieve:
            messages = knowledge.build_classification_messages(
                "PARK BRAKE BROKEN",
                self.allowed,
            )

        payload = json.loads(messages[1]["content"])

        self.assertEqual(
            payload["classifications"],
            self.allowed,
        )

        self.assertEqual(
            payload["breakdown_reason"],
            "PARK BRAKE BROKEN",
        )

        self.assertTrue(payload["reference_examples"])

        self.assertEqual(
            retrieve.call_args.kwargs["filters"],
            {"name": ["in", self.allowed]},
        )

    def test_empty_allowed_list_skips_retrieval(self):
        with patch.object(
            knowledge.frappe,
            "get_all",
        ) as retrieve:
            self.assertIsNone(
                knowledge.build_classification_messages(
                    "PARK BRAKE BROKEN",
                    [],
                )
            )

            retrieve.assert_not_called()


if __name__ == "__main__":
    unittest.main()
