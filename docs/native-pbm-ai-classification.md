# Native Frappe LLM - PBM Failure Classification

## Purpose

Integrate native Frappe Flow Model configuration with the existing
PBM automatic failure classification workflow.

The implementation retains the existing asynchronous request handling,
manual classification confirmation and save-time audit trail.

## Verified environment

- Frappe 16.61.0
- LiteLLM 1.103.2
- HTTPX 0.28.1
- Local Ollama Chat provider
- Tested model: qwen3:8b

Earlier Frappe versions have not been verified.

Native mode requires the Frappe Flow Model API and its LLM dependencies.
Direct Ollama remains the backward-compatible default.

## Connection methods

### Direct Ollama

Retains the existing classification connection.

Required settings:

- Local Ollama Endpoint
- Preferred Model
- Request Timeout
- Allowed Failure Classifications

A blank legacy connection method is interpreted as Direct Ollama.

### Native Frappe LLM

Uses native Frappe model configuration and permission validation
with restricted LiteLLM transport.

Required settings:

- Flow Model
- Request Timeout
- Allowed Failure Classifications

Legacy Ollama connection fields are not required in native mode.

## Flow Model configuration

Configure an enabled, non-embedding Flow Model:

- Provider: ollama_chat
- Model ID: ollama_chat/qwen3:8b
- Base URL: http://127.0.0.1:11434
- API key: empty

External providers and external endpoints are not supported.

Do not store credentials in model extra parameters.

## Authorization

Only System Managers may change the connection method
or selected Flow Model.

PBM users must retain their existing PBM permissions
and have read permission for the selected Flow Model.

Recommended restricted provisioning:

1. Create a dedicated PBM AI Model Access role.
2. Grant read-only Flow Model access to that role.
3. Restrict the selected Flow Model to approved roles.
4. Assign the dedicated role only to authorized PBM users.
5. Configure applicable User Permissions for the selected Flow Model.
6. Preserve existing Location and PBM permission restrictions.
7. Verify that unrelated models and Flow Agents remain inaccessible.

Do not grant broad Flow User or System Manager access
solely to enable PBM classification.

Role configuration and user permissions are site-specific.
This change does not automatically provision those permissions.

## Knowledge-assisted classification

The classifier retrieves relevant examples from existing
Breakdown Failure Classification descriptions.

Only configured allowed classifications are considered.

Reference examples guide the model without automatically
determining the final classification.

Generic breakdown reasons may return No Suggestion
without calling the model.

## Security controls

- Existing asynchronous request ownership is retained.
- Native execution checks the requesting user identity.
- Disabled accounts and missing PBM permissions are rejected.
- Native Flow Model permission validation is retained.
- Only local Ollama Chat models are supported.
- HTTP redirects and environment proxies are disabled.
- HTTP method and destination are restricted.
- Structured responses are validated against allowed classifications.
- Native connection failures do not fall back to Direct Ollama.
- Existing manual confirmation and audit mechanisms remain unchanged.

## Activation checklist

Perform deployment on LAB first.

1. Back up the application and site database.
2. Verify Frappe and dependency compatibility.
3. Deploy the reviewed application changes.
4. Run the required site migration and application build.
5. Restart only the intended bench services.
6. Keep Direct Ollama selected initially.
7. Verify existing classification functionality.
8. Configure the approved Flow Model and restricted permissions.
9. Verify authorized and unauthorized test accounts.
10. Select Native Frappe LLM and save the settings.
11. Verify classification, request handling and audit behaviour.
12. Obtain approval before wider activation.

## Functional verification examples

| Breakdown reason | Expected result |
| --- | --- |
| PARK BRAKE IS NOT WORKING | Braking System |
| WIRING HARNESS BROKEN | Electrical |
| STICK CYLINDER BROKEN | Hydraulic |
| FINAL DRIVE SEALS LEAKING | Transmission / Drivetrain |
| PUMP BROKEN | No Suggestion |

These examples are functional verification targets.
They do not establish overall model accuracy.

## Rollback

If native classification fails:

1. Log in as a System Manager.
2. Open AI Failure Classification Settings.
3. Restore valid Direct Ollama endpoint and model values if necessary.
4. Select Direct Ollama.
5. Save the settings.
6. Verify existing automatic classification.

This restores the existing connection path without
removing the native integration source code.

## Test evidence

The isolated upstream-based implementation passed 62 automated
tests, including 40 new permanent tests.

Coverage includes:

- Existing asynchronous classification and audit regression tests.
- Native worker execution and failure handling.
- Structured response validation.
- Knowledge retrieval.
- Flow Model configuration validation.
- Settings authorization.
- HTTP client configuration and destination guard validation.

Automated security tests use mocked dependencies.
They do not constitute comprehensive live network or permission testing.

Initial live LAB testing was performed before the final PR corrections.
Repeat live functional and authorization verification against
the final implementation before production activation.

## Deployment limitations

- Wider user authorization requires approval and provisioning.
- Native model accuracy depends on the selected model and master data.
- Local inference performance depends on available server resources.
- Compatibility with earlier Frappe versions remains unverified.
- Production deployment requires separate authorization.
