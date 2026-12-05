"""Interactive or unattended provider model deployment."""

import argparse
import shlex
import sys
from pathlib import Path
from typing import Any

from ai_grid_e2e.audit import event
from ai_grid_e2e.cli_support import ask_yes_no
from ai_grid_e2e.command_context import command_context, invocation
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.environment import cluster_access
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.models import (
    ModelOptions,
    apply_model,
    placement_clusters,
    plan_model,
    require_default_image_capacity,
)
from ai_grid_e2e.mutations import Confirmation, run_mutation
from ai_grid_e2e.provider_cli import resolve_provider_target


def model_arguments(command: argparse.ArgumentParser, *, undeploying: bool = False) -> None:
    command.add_argument("name", nargs="?", help="Model deployment ID and served model name")
    add_common_arguments(command, "interactive")
    writes = command.add_mutually_exclusive_group()
    writes.add_argument(
        "--apply",
        action="store_true",
        help="Remove model from provider Git catalog"
        if undeploying
        else "Save deployment to provider Git catalog",
    )
    writes.add_argument("--dry-run", action="store_true", help="Preview only, even interactively")
    add_common_arguments(
        command,
        "environment",
        "environment_context",
        "kubeconfig",
        "cluster",
        "context",
        "provider_context",
        "provider_url",
        "provider_namespace",
        "provider_route",
        "provider_ca_file",
        "provider_token_env",
        "provider_identity",
    )
    if undeploying:
        command.add_argument(
            "--confirm-model", metavar="NAME", help="Exact model name for CI deletion"
        )
        command.add_argument(
            "--allow-unmanaged",
            action="store_true",
            help="Allow removal of a reviewed model without a utility ownership marker",
        )
        add_common_arguments(command, "output")
        return
    command.add_argument("--uri", help="Artifact URI, e.g. hf://org/model")
    command.add_argument(
        "--target-cluster", action="append", help="Eligible ManagedCluster name; repeat for each"
    )
    command.add_argument(
        "--replicas", type=int, default=1, help="Static replicas per target (default: 1)"
    )
    command.add_argument(
        "--base-ref",
        action="append",
        help="Installed LLMInferenceServiceConfig preset; repeat for each",
    )
    command.add_argument("--runtime", help="Installed serving runtime name")
    command.add_argument(
        "--image", help="Serving container image; otherwise inherited from presets"
    )
    command.add_argument("--request", action="append", metavar="RESOURCE=QUANTITY")
    command.add_argument("--limit", action="append", metavar="RESOURCE=QUANTITY")
    add_common_arguments(command, "output")


def model_replay(
    args: argparse.Namespace, options: ModelOptions | str, *, apply: bool
) -> list[str]:
    args = invocation(args)
    name = options if isinstance(options, str) else options.name
    result = [args.verb, "model", name, "--apply" if apply else "--dry-run"]
    if args.environment.exists():
        result += ["--environment", str(args.environment.resolve())]
    for attribute in (
        "environment_context",
        "provider_context",
        "provider_url",
        "provider_namespace",
        "provider_route",
        "provider_ca_file",
        "provider_token_env",
        "provider_identity",
    ):
        value = getattr(args, attribute)
        if value is not None:
            result += ["--" + attribute.replace("_", "-"), str(value)]
    if original_kubeconfig := command_context(args).original_kubeconfig:
        result += [
            "--kubeconfig",
            str(Path(original_kubeconfig).expanduser().resolve()),
        ]
    if isinstance(options, str):
        return result
    result += ["--uri", options.uri, "--replicas", str(options.replicas)]
    for flag, values in (
        ("target-cluster", options.clusters),
        ("base-ref", options.base_refs),
        ("request", options.requests),
        ("limit", options.limits),
    ):
        for value in values:
            result += ["--" + flag, value]
    for flag in ("runtime", "image"):
        value = getattr(options, flag)
        if value:
            result += ["--" + flag, value]
    return result


def model_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    from ai_grid_e2e.cli_support import ask, prompt, show
    from ai_grid_e2e.provider_cli import provider_connection

    if args.verb == "undeploy":
        undeploy_command(args)
        return
    resolve_provider_target(args)
    for attribute, label in (("name", "Model deployment name"), ("uri", "Model artifact URI")):
        if not getattr(args, attribute):
            if not args.interactive:
                raise AgError("Provide a model NAME and --uri, or use --interactive.")
            args = args.with_options(**{attribute: prompt(label)})
    with provider_connection(args) as provider:
        if args.target_cluster is None and args.interactive:
            clusters = placement_clusters(provider)
            if not clusters:
                raise AgError("No eligible inference clusters reported by the provider.")
            print("Available inference clusters:", file=sys.stderr)
            for cluster in clusters:
                print("  - " + cluster, file=sys.stderr)
            args = args.with_options(target_cluster=[])
            for cluster in clusters:
                if ask_yes_no(f"Deploy on {cluster}?", ask):
                    args = args.with_options(target_cluster=[*args.target_cluster, cluster])
        if args.interactive and args.base_ref is None and args.image is None:
            ref = ask(
                "Installed serving preset name (--base-ref; for images use --image; "
                "blank uses the default NVIDIA vLLM image, which needs GPUs): "
            ).strip()
            args = args.with_options(base_ref=[ref] if ref else [])
        options = ModelOptions(
            args.name,
            args.uri,
            tuple(args.target_cluster or []),
            args.replicas,
            tuple(args.base_ref or []),
            args.runtime,
            args.image,
            tuple(args.request or []),
            tuple(args.limit or []),
        )
        target = args.state.provider_target
        hub = (
            cluster_access(args.state.environment, target.context)
            if target and target.context
            else None
        )
        require_default_image_capacity(options, hub)
        summary = plan_model(provider, options)
        event("plan", summary=summary)

        def apply_deployment() -> dict[str, Any]:
            try:
                return apply_model(provider, options)
            except AgError as exc:
                check = shlex.join(
                    ["ag", "get", "model", options.name, "--as", "provider", "-o", "json"]
                )
                exc.args = (f"{exc} Inspect with `{check}` using the same provider settings.",)
                raise

        run_mutation(
            args,
            summary,
            apply=apply_deployment,
            replay_arguments=lambda execute: model_replay(args, options, apply=execute),
            render=show,
            resource="model",
            name=options.name,
            reader=ask,
            question="Apply this deployment?",
            target={"provider_url": provider.base},
        )


def undeploy_command(args: argparse.Namespace) -> None:
    args = invocation(args)
    from ai_grid_e2e.cli_support import prompt, show
    from ai_grid_e2e.models import plan_undeploy, undeploy_model
    from ai_grid_e2e.provider_cli import provider_connection

    resolve_provider_target(args)
    if not args.name:
        if not args.interactive:
            raise AgError("Provide a model NAME or use --interactive.")
        args = args.with_options(name=prompt("Model deployment name to undeploy"))
    with provider_connection(args) as provider:
        summary = plan_undeploy(provider, args.name, allow_unmanaged=args.allow_unmanaged)
        event("plan", summary=summary)

        def apply_changes() -> dict[str, Any]:
            if not summary["actions"]:
                return {**summary, "status": "catalog-entry-absent", "completed_actions": []}
            return undeploy_model(
                provider,
                args.name,
                allow_unmanaged=args.allow_unmanaged,
                expected_version=summary["resource_version"],
            )

        def replay_fields(execute: bool) -> list[str]:
            return model_replay(args, args.name, apply=execute) + (
                ["--allow-unmanaged"] if args.allow_unmanaged else []
            )

        run_mutation(
            args,
            summary,
            apply=apply_changes,
            replay_arguments=replay_fields,
            render=show,
            resource="model",
            name=args.name,
            changed=bool(summary["actions"]),
            confirmation=Confirmation("model", args.name, args.confirm_model),
            target={"provider_url": provider.base},
        )
