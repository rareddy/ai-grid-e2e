"""Product assertions with bounded, secret-free failure messages."""

from typing import Any

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.responses import ApiResponse


class SmokeAssertionError(AgError):
    """A product observation did not satisfy the smoke assertion."""


def tenant_identity(identity: dict[str, Any], expected_subject: str) -> None:
    if identity.get("sub") != expected_subject:
        raise SmokeAssertionError("Authenticated tenant subject differs from the configured user.")


def available_model(models: list[dict[str, Any]], model_id: str) -> dict[str, Any]:
    matches = [model for model in models if model.get("id") == model_id]
    if len(matches) != 1:
        raise SmokeAssertionError("Expected exactly one visible entry for the configured M1 model.")
    model = matches[0]
    if model.get("ready") is not True or not isinstance(model.get("url"), str):
        raise SmokeAssertionError("The configured M1 model has no ready, advertised endpoint.")
    return model


def eligible_subscription(subscriptions: list[dict[str, Any]], name: str) -> None:
    matches = [s for s in subscriptions if s.get("subscription_id_header") == name]
    if len(matches) != 1:
        raise SmokeAssertionError("Expected exactly one eligible subscription for the tenant.")


def active_key(key: Any, *, name: str, subscription: str) -> None:
    if not isinstance(key, dict) or (
        key.get("name") != name
        or key.get("subscription") != subscription
        or key.get("status") != "active"
    ):
        raise SmokeAssertionError("Created key is not active with the intended subscription/name.")


def successful_chat(responses: list[dict[str, Any]], evidence: list[ApiResponse]) -> None:
    if len(evidence) != 1 or evidence[0].status_code != 200:
        raise SmokeAssertionError("Expected one HTTP 200 inference response.")
    if len(responses) != 1:
        raise SmokeAssertionError("Expected one non-streaming chat completion.")
    choices = responses[0].get("choices")
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise SmokeAssertionError("Chat completion has no usable choice.")
    message = choices[0].get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise SmokeAssertionError("Chat completion has no nonempty assistant content.")
