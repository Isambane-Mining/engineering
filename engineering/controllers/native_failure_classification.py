"""Restricted native LLM transport for PBM classification."""

import json

import frappe

from engineering.engineering.doctype.ai_failure_classification_settings.ai_failure_classification_settings import (
    validate_native_flow_model,
    validate_ollama_endpoint,
)


def request_native_classification(model_name, messages, schema, timeout):
    """Request a structured classification from an approved local model."""

    import httpx
    import litellm

    from frappe.flow.lib.model import litellm_route
    from litellm.llms.custom_httpx.http_handler import HTTPHandler

    config = validate_native_flow_model(model_name)

    model, endpoint = litellm_route(
        config["model"],
        config.get("api_base"),
    )

    endpoint = validate_ollama_endpoint(endpoint)

    timeout = int(timeout)

    if not 1 <= timeout <= 120:
        frappe.throw("Invalid AI classification timeout.")

    target = httpx.URL(endpoint + "/api/chat")

    def guard_request(request):
        if request.method != "POST" or request.url != target:
            raise RuntimeError("Unexpected AI HTTP destination.")

    with httpx.Client(
        trust_env=False,
        follow_redirects=False,
        timeout=timeout,
        event_hooks={"request": [guard_request]},
    ) as client:

        handler = HTTPHandler(client=client)

        response = litellm.completion(
            model=model,
            api_base=endpoint,
            client=handler,
            messages=messages,
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "failure_classification",
                    "strict": True,
                    "schema": schema,
                },
            },
            temperature=0,
            reasoning_effort="none",
            max_tokens=100,
            timeout=timeout,
            num_retries=0,
        )

    choice = response.choices[0]

    if choice.finish_reason != "stop":
        raise ValueError("Incomplete AI classification response.")

    answer = json.loads(choice.message.content)

    if not isinstance(answer, dict):
        raise ValueError("Invalid AI classification response.")

    if set(answer) != {"classification"}:
        raise ValueError("Invalid AI classification fields.")

    classification = answer["classification"]

    allowed = schema["properties"]["classification"]["enum"]

    if classification is not None:
        if not isinstance(classification, str):
            raise ValueError("Invalid classification type.")

        if classification not in allowed:
            raise ValueError("Classification is not allowed.")

    return {
        "classification": classification,
        "model": model.removeprefix("ollama_chat/"),
    }
