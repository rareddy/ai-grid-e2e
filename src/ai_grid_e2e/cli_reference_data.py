"""Reviewed Markdown descriptions/examples; parser metadata owns flags/defaults."""

from dataclasses import dataclass
from importlib.resources import files
from typing import Any

import yaml


@dataclass(frozen=True)
class Reference:
    summary: str
    examples: tuple[str, ...]
    guides: tuple[str, ...] = ()
    notes: str = ""
    manifest: dict[str, Any] | None = None
    manifest_options: tuple[str, ...] = ()


def load_references() -> dict[tuple[str, ...], Reference]:
    result = {}
    for resource in sorted(
        files("ai_grid_e2e").joinpath("reference_templates").iterdir(), key=lambda r: r.name
    ):
        if resource.name == "configuration.md" or not resource.name.endswith(".md"):
            continue
        _, frontmatter, notes = resource.read_text().split("---", 2)
        data: dict[str, Any] = yaml.safe_load(frontmatter)
        path = tuple(data["command"])
        if path in result:
            raise ValueError("Duplicate CLI reference command template")
        result[path] = Reference(
            data["summary"],
            tuple(data["examples"]),
            tuple(data["guides"]),
            notes.strip(),
            data.get("manifest"),
            tuple(data.get("manifest_options", ())),
        )
    return result


COMMANDS = load_references()
CONFIGURATION_GUIDE = (
    files("ai_grid_e2e").joinpath("reference_templates/configuration.md").read_text()
)

# Existing operation arguments without help. New undocumented options fail generation.
OPTION_HELP = {
    "allow_unmanaged": "Allow reviewed cleanup without utility ownership; retain other guards.",
    "api_key_env": "Environment variable containing the inference API-key secret.",
    "api_key_file": "Private regular file containing the inference API key (mode 0600).",
    "apply": "Execute the previewed write after applicable confirmation/ownership checks.",
    "broker_client_id": "Existing confidential OIDC broker client in the company realm.",
    "description": "Resource description.",
    "dry_run": "Preview without writing, including in interactive mode.",
    "email": "User email address; reference-IdP provisioning marks it verified by default.",
    "first_name": "User's given name.",
    "last_name": "User's family name.",
    "limit": "Container resource limit as RESOURCE=QUANTITY; repeat for each resource.",
    "patch": "JSON merge patch; use --patch-file for sensitive input and file-based replay.",
    "patch_file": "File containing a restricted JSON merge patch.",
    "priority": "Subscription priority passed to the provider.",
    "request": "Container resource request as RESOURCE=QUANTITY; repeat as needed.",
    "state_dir": "Private local ownership-receipt directory scoped by target/identity.",
    "stream": "Request streaming chat output; emit JSON events until the final [DONE].",
    "type": "Patch format; only JSON merge patch is supported.",
}
