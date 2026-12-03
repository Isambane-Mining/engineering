import frappe
from frappe.model.document import Document
from frappe.utils import cint


def validate_ollama_endpoint(endpoint):
    """Validate the configured local Ollama endpoint."""
    from urllib.parse import urlparse

    endpoint = (endpoint or "").strip().rstrip("/")
    parsed = urlparse(endpoint)

    if (
        parsed.scheme != "http"
        or parsed.hostname not in ("127.0.0.1", "localhost")
        or parsed.username
        or parsed.password
        or parsed.path not in ("", "/")
        or parsed.query
        or parsed.fragment
        or not parsed.port
    ):
        frappe.throw("Invalid local Ollama endpoint.")

    return endpoint


class AIFailureClassificationSettings(Document):

    def validate(self):
        timeout = cint(self.request_timeout)

        if not 1 <= timeout <= 120:
            frappe.throw(
                "Request Timeout must be between 1 and 120 seconds."
            )

        self.request_timeout = timeout

        connection_method = (
            self.get("connection_method") or "Direct Ollama"
        )

        if connection_method not in (
            "Direct Ollama",
            "Native Frappe LLM",
        ):
            frappe.throw("Invalid AI Connection Method.")

        self.connection_method = connection_method

        if connection_method == "Direct Ollama":
            self.ollama_endpoint = validate_ollama_endpoint(
                self.ollama_endpoint
            )

            if not (self.preferred_model or "").strip():
                frappe.throw("Preferred Model is required.")

            self.preferred_model = self.preferred_model.strip()

        previous = self.get_doc_before_save()

        previous_method = (
            previous.get("connection_method") or "Direct Ollama"
            if previous else "Direct Ollama"
        )

        previous_model = (
            previous.get("flow_model") or ""
            if previous else ""
        )

        current_model = self.get("flow_model") or ""

        native_settings_changed = (
            connection_method != previous_method
            or current_model != previous_model
        )

        if native_settings_changed:
            frappe.only_for("System Manager")

        if connection_method == "Native Frappe LLM":
            if native_settings_changed:
                validate_native_flow_model(current_model)
            elif not current_model:
                frappe.throw("Flow Model is required.")

        seen = set()

        for row in self.allowed_classifications or []:
            classification = row.failure_classification

            if classification in seen:
                frappe.throw(
                    f"Duplicate allowed classification: {classification}"
                )

            seen.add(classification)


@frappe.whitelist(methods=["POST"])
def get_available_models():
    """Retrieve installed models from the configured Ollama server."""
    import json
    import urllib.error
    import urllib.request

    frappe.only_for((
        "System Manager",
        "Engineering Manager",
        "Engineering Area Manager",
    ))

    settings = frappe.get_single(
        "AI Failure Classification Settings"
    )

    endpoint = validate_ollama_endpoint(
        settings.ollama_endpoint
    )

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        NoRedirect(),
    )

    request = urllib.request.Request(
        endpoint + "/api/tags",
        method="GET",
    )

    try:
        with opener.open(request, timeout=5) as response:
            payload = json.load(response)

        if not isinstance(payload, dict):
            raise ValueError("Invalid Ollama response")

        models = payload.get("models", [])

        if not isinstance(models, list):
            raise ValueError("Invalid model list")

        return [
            item["name"]
            for item in models
            if isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and item["name"]
        ]

    except (
        urllib.error.URLError,
        OSError,
        ValueError,
        TypeError,
    ):
        frappe.throw("Unable to retrieve Ollama models.")


def validate_native_flow_model(model_name):
    """Validate a local Flow Model without making an AI request."""

    if not model_name:
        frappe.throw("Flow Model is required.")

    from frappe.flow.lib.model import (
        model_config,
        litellm_route,
    )

    config = model_config(model_name)

    flow_model = frappe.get_doc("Flow Model", model_name)

    if not flow_model.enabled:
        frappe.throw("The selected Flow Model is disabled.")

    if flow_model.embedding:
        frappe.throw(
            "Embedding models cannot be used for PBM classification."
        )

    if flow_model.provider != "ollama_chat":
        frappe.throw(
            "Only the local Ollama Chat provider is supported."
        )

    model, endpoint = litellm_route(
        config["model"],
        config.get("api_base"),
    )

    if not model.startswith("ollama_chat/"):
        frappe.throw(
            "Only local Ollama chat models are supported."
        )

    if not model.removeprefix("ollama_chat/").strip():
        frappe.throw("Invalid Ollama model.")

    validate_ollama_endpoint(endpoint)

    if config.get("api_key"):
        frappe.throw(
            "API keys are not supported for local PBM classification."
        )

    return config
