"""Read one declarative resource document and select its existing CLI operation."""

import argparse
import hashlib
import sys
from collections.abc import Hashable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from ai_grid_e2e.audit import event
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import ValidationError

API_VERSION = "ai-grid.io/v1alpha1"
MAX_DOCUMENT = 1024 * 1024
# Document fields describe resources; execution, credentials and confirmations stay in flags.
FIELDS: dict[str, dict[str, str]] = {
    "Realm": {},
    "Group": {},
    "User": {
        "email": "email",
        "firstName": "first_name",
        "lastName": "last_name",
        "groups": "group",
        "roles": "role",
        "organization": "organization_alias",
        "passwordEnv": "password_env",
        "permanentPassword": "permanent_password",
        "verifyTestEmail": "verify_test_email",
    },
    "Organization": {
        "domains": "domain",
        "realm": "realm",
        "issuer": "issuer",
        "brokerClientId": "broker_client_id",
        "clientSecretName": "client_secret_name",
    },
    "Subscription": {
        "realm": "realm",
        "groups": "group",
        "models": "model",
        "tokenLimit": "token_limit",
        "window": "window",
        "unlimited": "unlimited",
        "priority": "priority",
        "description": "description",
    },
    "Model": {
        "uri": "uri",
        "targetClusters": "target_cluster",
        "replicas": "replicas",
        "baseRefs": "base_ref",
        "runtime": "runtime",
        "image": "image",
        "requests": "request",
        "limits": "limit",
    },
    "APIKey": {
        "subscription": "subscription",
        "expiresIn": "expires_in",
        "description": "description",
    },
    "Cluster": {},
}
RESOURCE_NAMES = {kind: kind.lower() for kind in FIELDS} | {"APIKey": "api-key"}
VERBS = {
    "create": {"Realm", "Group", "User", "Organization", "Subscription", "APIKey"},
    "remove": {"Realm", "Group", "User", "Organization", "Subscription", "APIKey"},
    "deploy": {"Model"},
    "undeploy": {"Model"},
    "get": set(FIELDS),
    "patch": {"Model", "Subscription", "Organization", "Cluster", "User"},
}


@dataclass(frozen=True)
class Resource:
    kind: str
    name: str
    metadata: dict[str, Any]
    spec: dict[str, Any]


class ResourceLoader(yaml.SafeLoader):
    """Reject duplicate keys and YAML aliases before constructing a document."""

    def construct_mapping(self, node: yaml.Node, deep: bool = False) -> dict[Hashable, Any]:
        if not isinstance(node, yaml.MappingNode):
            raise ValidationError("Resource document requires an object.")
        result: dict[Hashable, Any] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise ValidationError("Resource keys must be unique strings.")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


def read_resource(filename: str) -> Resource:
    try:
        if filename == "-":
            raw = sys.stdin.read(MAX_DOCUMENT + 1)
        else:
            with Path(filename).open() as stream:
                raw = stream.read(MAX_DOCUMENT + 1)
        if len(raw.encode()) > MAX_DOCUMENT:
            raise ValidationError("Resource document exceeds 1 MiB.")
        if any(isinstance(t, (yaml.AliasToken, yaml.AnchorToken)) for t in yaml.scan(raw)):
            raise ValidationError("Resource documents must not use YAML anchors or aliases.")
        value = yaml.load(raw, Loader=ResourceLoader)
    except (OSError, UnicodeError, yaml.YAMLError, RecursionError):
        raise ValidationError(
            "Cannot read a single valid YAML/JSON resource document; contents omitted."
        ) from None
    if not isinstance(value, dict) or set(value) - {"apiVersion", "kind", "metadata", "spec"}:
        raise ValidationError(
            "Use a resource document with apiVersion, kind, metadata and optional spec."
        )
    if (
        value.get("apiVersion") != API_VERSION
        or not isinstance(value.get("kind"), str)
        or value["kind"] not in FIELDS
    ):
        raise ValidationError(
            "Unsupported resource apiVersion or kind; see the resource-file guide."
        )
    kind = value["kind"]
    metadata, spec = value.get("metadata"), value.get("spec", {})
    allowed_metadata = (
        {"name"}
        | ({"realm"} if kind in ("User", "Group") else set())
        | ({"organization"} if kind == "Subscription" else set())
    )
    if (
        not isinstance(metadata, dict)
        or set(metadata) - allowed_metadata
        or any(not isinstance(v, str) or not v.strip() for v in metadata.values())
        or not metadata.get("name")
        or not isinstance(spec, dict)
        or set(spec) - FIELDS[kind].keys()
    ):
        raise ValidationError(
            "Invalid metadata/spec fields; connection and execution options belong in flags."
        )
    if kind in ("User", "Group") and not metadata.get("realm"):
        raise ValidationError("User/Group resources require metadata.realm.")
    event("resource_file_loaded", sha256=hashlib.sha256(raw.encode()).hexdigest(), kind=kind)
    return Resource(kind, metadata["name"], metadata, spec)


def add_arguments(root: argparse.ArgumentParser, path: tuple[str, ...] = ()) -> None:
    children = [a for a in root._actions if isinstance(a, argparse._SubParsersAction)]
    if not children:
        add_common_arguments(root, "debug", "verbose")
    if (
        path
        and path[0] in VERBS
        and (
            len(path) == 1
            or path[1] in {RESOURCE_NAMES[k] for k in VERBS[path[0]]}
            or (path[0] == "get" and path[1].removesuffix("s") in RESOURCE_NAMES.values())
        )
    ):
        root.add_argument(
            "-f", "--filename", type=Path, help="YAML/JSON resource document, or - for stdin"
        )
    for sub in children:
        seen = set()
        for name, child in sub.choices.items():
            if id(child) not in seen:
                seen.add(id(child))
                add_arguments(child, (*path, name))


def document_arguments(root: argparse.ArgumentParser, argv: list[str]) -> list[str]:
    """Resolve -f before argparse's resource subcommand; never contact the target."""
    found: list[tuple[int, int, str]] = []
    for i, word in enumerate(argv):
        if word in ("-f", "--filename"):
            if i + 1 >= len(argv):
                raise ValidationError("-f/--filename requires a resource file or -.")
            found.append((i, 2, argv[i + 1]))
        elif word.startswith("--filename="):
            found.append((i, 1, word.partition("=")[2]))
        elif word.startswith("-f") and not word.startswith("--") and len(word) > 2:
            found.append((i, 1, word[2:]))
    if not found or any(word in ("-h", "--help") for word in argv):
        return argv
    if len(found) != 1 or not argv or argv[0] not in VERBS:
        raise ValidationError(
            "Use one resource file with create, remove, deploy, undeploy, get or patch."
        )
    index, count, filename = found[0]
    resource = read_resource(filename)
    verb, kind = argv[0], RESOURCE_NAMES[resource.kind]
    if resource.kind not in VERBS[verb]:
        raise ValidationError(
            "This verb does not support the document kind; models use deploy/undeploy."
        )
    expanded = argv[:index] + argv[index + count :]
    verbs = next(a for a in root._actions if isinstance(a, argparse._SubParsersAction))
    parent = verbs.choices[verb]
    sub = next(a for a in parent._actions if isinstance(a, argparse._SubParsersAction))
    if len(expanded) > 1 and expanded[1] in sub.choices:
        selected = expanded[1]
        if sub.choices[selected] is not sub.choices.get(kind):
            raise ValidationError("Command resource and document kind differ.")
    else:
        expanded.insert(1, kind)
    command = sub.choices[expanded[1]]
    # A document is a complete resource input, so resource flags/names cannot override it.
    operations = {
        a.dest: a
        for a in command._actions
        if not getattr(a, "configuration_group", None)
        and a.dest
        not in {
            "help",
            "filename",
            "apply",
            "dry_run",
            "allow_unmanaged",
            "state_dir",
            "secret_file",
            "patch",
            "patch_file",
            "type",
            "access",
        }
        and not a.dest.startswith("confirm_")
    }
    option_actions = {flag: a for a in command._actions for flag in a.option_strings}
    i = 2
    while i < len(expanded):
        word = expanded[i]
        flag = word.split("=", 1)[0]
        action = option_actions.get(flag)
        if action is None and word.startswith("-") and len(word) > 2:
            action = option_actions.get(word[:2])
        if action is None:
            raise ValidationError("Do not combine resource names or unrecognized flags with -f.")
        if action.dest in operations:
            raise ValidationError(
                "Use the document for resource fields; do not combine resource flags with -f."
            )
        i += 1 if action.nargs == 0 or "=" in word or flag not in option_actions else 2
    values: dict[str, Any] = {"name": resource.name}
    for field in ("realm", "organization"):
        if field in resource.metadata:
            values[field] = resource.metadata[field]
    creating = verb in ("create", "deploy")
    if creating:
        values.update({FIELDS[resource.kind][key]: value for key, value in resource.spec.items()})
        if resource.kind == "User" and resource.spec.get("groups") == []:
            values.pop("group")
            values["no_groups"] = True
        if resource.kind == "Subscription" and not values.get("organization"):
            raise ValidationError("Subscription creation requires metadata.organization.")
        if resource.kind == "Subscription" and (not values.get("group") or not values.get("model")):
            raise ValidationError("Subscription creation requires spec.groups and spec.models.")
        if resource.kind == "Model" and (not values.get("uri") or not values.get("target_cluster")):
            raise ValidationError("Model deployment requires spec.uri and spec.targetClusters.")
        if resource.kind == "APIKey" and not values.get("subscription"):
            raise ValidationError("APIKey creation requires spec.subscription.")
    # Removal needs organization scope; reads/patches identify subscriptions by exact ID/name.
    if verb != "remove" and not creating:
        values.pop("organization", None)
    if verb == "remove" and resource.kind == "Subscription" and not values.get("organization"):
        raise ValidationError("Subscription removal requires metadata.organization.")
    actions = {a.dest: a for a in command._actions}
    for name, value in values.items():
        action = actions[name]
        if not action.option_strings:
            continue
        items = value if isinstance(action, argparse._AppendAction) else [value]
        if not isinstance(items, list) or not items:
            raise ValidationError("Repeatable resource fields require nonempty arrays.")
        for item in items:
            if action.nargs == 0:
                if type(item) is not bool:
                    raise ValidationError("Resource boolean fields require booleans.")
                if item:
                    expanded.append(action.option_strings[0])
                continue
            if action.type is int:
                if type(item) is not int:
                    raise ValidationError("Resource integer fields require integers.")
            elif not isinstance(item, str) or not item.strip():
                raise ValidationError("Resource text fields require nonempty strings.")
            # Equals keeps option-like values from becoming executable flags.
            expanded.append(action.option_strings[0] + "=" + str(item))
    return [*expanded, "--", resource.name]
