"""Model deployment planning and verified Git catalog creation."""

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from urllib.parse import urlsplit

from ai_grid_e2e.cluster_discovery import oc
from ai_grid_e2e.errors import AgError, HttpStatusError
from ai_grid_e2e.ownership import Annotation, OwnershipMarker, require_owned
from ai_grid_e2e.provider import Provider

MODEL_MARKER = OwnershipMarker("model", Annotation("ag-owner"))


def quantity(value: str) -> Decimal:
    """Parse common nonnegative Kubernetes quantities; reject unsupported notation."""
    match = re.fullmatch(
        r"([0-9]+(?:\.[0-9]+)?|\.[0-9]+)([numkKMGTPE]|[KMGTPE]i|[eE][+-]?[0-9]{1,3})?", value
    )
    if not match or len(value) > 64:
        raise AgError("Resource quantities must be nonnegative Kubernetes quantities.")
    number, suffix = match.groups()
    suffix = suffix or ""
    if suffix.endswith("i"):
        factor = Decimal(1024) ** ("KMGTPE".index(suffix[0]) + 1)
    elif suffix.startswith(("e", "E")) and len(suffix) > 1:
        factor = Decimal(10) ** int(suffix[1:])
    else:
        factor = (
            Decimal(10)
            ** {
                "": 0,
                "n": -9,
                "u": -6,
                "m": -3,
                "k": 3,
                "K": 3,
                "M": 6,
                "G": 9,
                "T": 12,
                "P": 15,
                "E": 18,
            }[suffix]
        )
    return Decimal(number) * factor


def resources(entries: tuple[str, ...]) -> dict[str, str]:
    result = {}
    for entry in entries:
        name, separator, value = entry.partition("=")
        if not separator or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9./_-]*", name):
            raise AgError("Resources must use NAME=QUANTITY, e.g. memory=8Gi.")
        if name in result:
            raise AgError("Duplicate resource name; specify each resource once per map.")
        parsed = quantity(value)
        if "/" in name and parsed != parsed.to_integral_value():
            raise AgError("Extended resources such as GPUs require integral quantities.")
        result[name] = value
    return result


@dataclass(frozen=True)
class ModelOptions:
    name: str
    uri: str
    clusters: tuple[str, ...]
    replicas: int = 1
    base_refs: tuple[str, ...] = ()
    runtime: str | None = None
    image: str | None = None
    requests: tuple[str, ...] = ()
    limits: tuple[str, ...] = ()

    def desired(self) -> dict[str, Any]:
        if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", self.name):
            raise AgError("Model name must be a DNS label of at most 63 characters.")
        try:
            source = urlsplit(self.uri)
            valid = (
                source.scheme in ("hf", "oci", "s3", "pvc", "http", "https")
                and source.netloc
                and source.hostname
                and not source.username
                and not source.password
                and not source.query
                and not source.fragment
                and not any(char.isspace() or ord(char) < 32 for char in self.uri)
                and len(self.uri) <= 2048
            )
        except ValueError:
            valid = False
        if not valid:
            raise AgError("Use a supported model URI without credentials, query, or fragment.")
        if not self.clusters or len(set(self.clusters)) != len(self.clusters):
            raise AgError("Select at least one unique target cluster.")
        if any(any(char in ref for char in "/:@") for ref in self.base_refs):
            raise AgError(
                "Serving presets are installed configuration names; "
                "pass a container image with --image instead of --base-ref."
            )
        if not 0 <= self.replicas <= 99:
            raise AgError("Replicas must be between 0 and 99.")
        for value in (*self.base_refs, *self.clusters, self.runtime, self.image):
            if value is not None and (not value or any(char.isspace() for char in value)):
                raise AgError(
                    "Preset, runtime, image and cluster names must be nonblank without whitespace."
                )
        requests, limits = resources(self.requests), resources(self.limits)
        for name, value in requests.items():
            if "/" in name or name.startswith("hugepages-"):
                limits.setdefault(name, value)
                if quantity(value) != quantity(limits[name]):
                    raise AgError(
                        "Extended resources and hugepages require equal requests and limits."
                    )
            if name in limits and quantity(value) > quantity(limits[name]):
                raise AgError("Resource requests cannot exceed limits.")
        spec: dict[str, Any] = {
            "model": {"uri": self.uri},
            "replicas": self.replicas,
            "router": {"managedRoute": True, "scheduler": True},
            "placement": {
                "labelSelector": {
                    "matchExpressions": [
                        {"key": "name", "operator": "In", "values": sorted(self.clusters)}
                    ]
                }
            },
        }
        if self.base_refs:
            spec["baseRefs"] = list(self.base_refs)
        if self.runtime:
            spec["runtime"] = self.runtime
        main: dict[str, Any] = {}
        for key, setting in (("image", self.image), ("requests", requests), ("limits", limits)):
            if setting:
                main[key] = setting
        if main:
            spec["main"] = main
        return {"id": self.name, "metadata": {"name": self.name}, "spec": spec}


GPU_RESOURCE = "nvidia.com/gpu"


def gpu_capacity(cluster: str, context: str, kubeconfig: str | None = None) -> Decimal:
    """Read a cluster's allocatable NVIDIA GPUs as ACM reports them on the hub."""
    try:
        document = json.loads(
            oc(
                ["get", "managedcluster", cluster, "-o", "json", "--request-timeout=30s"],
                context,
                kubeconfig,
            )
        )
        allocatable = document.get("status", {}).get("allocatable") or {}
        value = allocatable.get(GPU_RESOURCE, "0")
    except (ValueError, AttributeError):
        raise AgError(f"Hub returned unexpected ManagedCluster JSON for {cluster}.") from None
    return quantity(str(value))


def require_default_image_capacity(
    options: "ModelOptions", context: str | None, kubeconfig: str | None = None
) -> None:
    """Refuse a deployment whose default NVIDIA vLLM image can't run on a target cluster.

    Without presets or an image, KServe's default llm-template runs vLLM for NVIDIA
    GPUs (provider backend model_type.proto, ModelContainer.image).
    """
    if options.base_refs or options.image:
        return
    remedy = (
        "Add --base-ref with a serving preset installed on the target clusters "
        "(for example a CPU LLMInferenceServiceConfig) or --image."
    )
    if not context:
        raise AgError(
            "No preset or image given, so the default NVIDIA vLLM image would apply, and "
            "GPU capacity can't be checked without a hub context (--provider-context). " + remedy
        )
    missing = [
        cluster
        for cluster in sorted(options.clusters)
        if gpu_capacity(cluster, context, kubeconfig) <= 0
    ]
    if missing:
        raise AgError(
            "No preset or image given, so the default NVIDIA vLLM image would apply, but "
            f"these target clusters have no allocatable {GPU_RESOURCE}: {', '.join(missing)}. "
            + remedy
        )


def placement_clusters(provider: Provider) -> list[str]:
    response = provider.call("Models", "ListPlacementClusters", {})
    clusters = response.get("clusters", []) if response else []
    if not isinstance(clusters, list) or any(not isinstance(c, str) or not c for c in clusters):
        raise AgError("Unexpected provider placement-cluster response.")
    return sorted(set(clusters))


def plan_model(provider: Provider, options: ModelOptions) -> dict[str, Any]:
    desired = options.desired()
    eligible = placement_clusters(provider)
    if set(options.clusters) - set(eligible):
        raise AgError(
            "Selected target clusters are not eligible: "
            + ", ".join(sorted(set(options.clusters) - set(eligible)))
            + ". Current eligible clusters: "
            + (", ".join(eligible) or "none")
            + ". Eligibility is rechecked through CPA before preview and apply."
        )
    existing = provider.call("Models", "Get", {"id": options.name}, optional=True)
    if existing is not None:
        raise AgError(
            "Model already exists; choose a new name. Existing deployments are never overwritten."
        )
    warnings = [
        "Saving to Git starts reconciliation; readiness and inference need separate validation."
    ]
    if not options.base_refs and not options.image:
        warnings.append(
            "No preset or image supplied: the platform's default NVIDIA vLLM image applies. "
            "Check GPU capacity and model compatibility."
        )
    return {
        "status": "preview",
        "provider_url": provider.base,
        "model": options.name,
        "desired": desired,
        "warnings": warnings,
        "actions": [
            "Create model in provider Git catalog on: " + ", ".join(sorted(options.clusters))
        ],
    }


def contains(actual: Any, expected: Any) -> bool:
    """Verify requested fields while allowing output-only fields and server defaults."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            contains(actual.get(k), v) for k, v in expected.items()
        )
    if isinstance(expected, list):
        return (
            isinstance(actual, list)
            and len(actual) == len(expected)
            and all(contains(a, e) for a, e in zip(actual, expected, strict=True))
        )
    return bool(actual == expected)


def apply_model(provider: Provider, options: ModelOptions) -> dict[str, Any]:
    plan = plan_model(provider, options)
    desired = options.desired()
    MODEL_MARKER.stamp(desired)
    guidance = "Inspect the provider catalog before retrying."
    try:
        provider.call("Models", "Create", {"object": desired})
    except AgError as exc:
        if isinstance(exc, HttpStatusError) and exc.status_code < 500 and exc.status_code != 408:
            raise
        # Keep the original category and HTTP metadata for structured output and audit.
        exc.args = (f"{exc} Submission is unconfirmed; the model may have been saved. {guidance}",)
        raise
    try:
        response = provider.call("Models", "Get", {"id": options.name})
    except AgError as exc:
        exc.args = (
            f"{exc} Provider accepted creation, but catalog verification failed. {guidance}",
        )
        raise
    if not response or not contains(response.get("object"), desired):
        raise AgError(
            "Model may have been saved, but catalog readback did not match. "
            f"{guidance} No rollback attempted."
        )
    return {
        **plan,
        "status": "saved",
        "message": "Deployment submitted; provider catalog verified. "
        "Cluster readiness and inference have not been verified.",
        "catalog_verified": True,
        "deployment_verified": False,
        "completed_actions": plan["actions"],
    }


def plan_undeploy(
    provider: Provider, name: str, *, allow_unmanaged: bool = False
) -> dict[str, Any]:
    """Plan whole-model removal without requiring healthy placement clusters."""
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", name):
        raise AgError("Model name must be a DNS label of at most 63 characters.")
    summary: dict[str, Any] = {
        "status": "preview",
        "provider_url": provider.base,
        "model": name,
        "confirmation_target": name,
        "actions": [],
        "warnings": [
            "Undeploy removes this model from all target clusters and ingress via GitOps. "
            "Catalog absence does not verify live cleanup or traffic withdrawal.",
            "The provider rejects deletion while subscriptions reference this model; "
            "subscriptions and credentials are not deleted by this command.",
        ],
        "resource_version": None,
    }
    response = provider.call("Models", "Get", {"id": name}, optional=True)
    if response is None:
        return summary
    obj = response.get("object")
    if not isinstance(obj, dict) or obj.get("id") != name:
        raise AgError("Unexpected model identity in provider response; refusing undeploy.")
    metadata = obj.get("metadata", {})
    summary["warnings"].extend(
        require_owned(MODEL_MARKER.owns(obj), "model", allow_unmanaged=allow_unmanaged)
    )
    version = metadata.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version <= 0:
        raise AgError("Model has no valid catalog version; refusing unlocked deletion.")
    summary["resource_version"] = version
    summary["actions"] = [
        "Delete model from provider Git catalog and all placement indexes: " + name
    ]
    return summary


def undeploy_model(
    provider: Provider,
    name: str,
    *,
    allow_unmanaged: bool = False,
    expected_version: int | None = None,
) -> dict[str, Any]:
    plan = plan_undeploy(provider, name, allow_unmanaged=allow_unmanaged)
    if plan["actions"]:
        version = plan["resource_version"]
        if expected_version is not None and version != expected_version:
            raise AgError("Model changed after preview; review a fresh preview before undeploying.")
        provider.call("Models", "Delete", {"id": name, "resourceVersion": version})
        if provider.call("Models", "Get", {"id": name}, optional=True) is not None:
            raise AgError(
                "Model deletion was accepted but catalog entry remains; inspect before retrying."
            )
    return {**plan, "status": "catalog-entry-absent", "completed_actions": plan["actions"]}
