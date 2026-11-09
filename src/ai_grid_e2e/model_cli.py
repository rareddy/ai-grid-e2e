"""Interactive or unattended provider model deployment."""

import argparse
import sys
from contextlib import redirect_stdout
from pathlib import Path

from ai_grid_e2e.audit import event, replay
from ai_grid_e2e.configuration import add_common_arguments
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.models import ModelOptions, apply_model, placement_clusters, plan_model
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
    ):
        value = getattr(args, attribute)
        if value is not None:
            result += ["--" + attribute.replace("_", "-"), str(value)]
    if args.original_kubeconfig:
        result += ["--kubeconfig", str(Path(args.original_kubeconfig).expanduser().resolve())]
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
            setattr(args, attribute, prompt(label))
    with provider_connection(args) as provider:
        if args.target_cluster is None and args.interactive:
            clusters = placement_clusters(provider)
            if not clusters:
                raise AgError("No eligible inference clusters reported by the provider.")
            print("Available inference clusters:", file=sys.stderr)
            for cluster in clusters:
                print("  - " + cluster, file=sys.stderr)
            args.target_cluster = []
            for cluster in clusters:
                while True:
                    answer = ask(f"Deploy on {cluster}? [y/N]: ").strip().lower()
                    if answer in ("", "n", "no", "y", "yes"):
                        if answer in ("y", "yes"):
                            args.target_cluster.append(cluster)
                        break
                    print("Enter yes or no.", file=sys.stderr)
        if args.interactive and args.base_ref is None and args.image is None:
            ref = ask("Installed serving preset (blank uses KServe defaults): ").strip()
            args.base_ref = [ref] if ref else []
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
        summary = plan_model(provider, options)
        event("plan", summary=summary)
        apply = args.apply
        offered = args.interactive and not args.dry_run and not apply
        if args.output == "json" and (apply or offered):
            if offered:
                with redirect_stdout(sys.stderr):
                    show(summary, "text")
        else:
            show(summary, args.output)
        if offered:
            apply = ask("Apply this deployment? [y/N]: ").strip().lower() in ("y", "yes")
        event(
            "execution",
            apply=apply,
            target={"provider_url": provider.base},
            **replay(model_replay(args, options, apply=apply)),
        )
        if apply:
            show(apply_model(provider, options), args.output)
        elif args.output == "json" and offered:
            show(summary, args.output)
        elif args.output != "json":
            print("Preview only. Re-run with --apply to deploy.")


def undeploy_command(args: argparse.Namespace) -> None:
    from ai_grid_e2e.cli_support import confirm_removal, prompt, show
    from ai_grid_e2e.models import plan_undeploy, undeploy_model
    from ai_grid_e2e.provider_cli import provider_connection

    resolve_provider_target(args)
    if not args.name:
        if not args.interactive:
            raise AgError("Provide a model NAME or use --interactive.")
        args.name = prompt("Model deployment name to undeploy")
    with provider_connection(args) as provider:
        summary = plan_undeploy(provider, args.name, allow_unmanaged=args.allow_unmanaged)
        event("plan", summary=summary)
        execute = args.apply or (args.interactive and not args.dry_run)
        deferred = args.output == "json" and execute
        if deferred and summary["actions"]:
            with redirect_stdout(sys.stderr):
                show(summary, "text")
        elif not deferred:
            show(summary, args.output)
        if execute and summary["actions"]:
            confirm_removal(args, args.name)
        # Reuse resolved host replay fields; no deployment inputs or destructive
        # confirmation is included, so replay requires fresh confirmation.
        replay_args = model_replay(args, args.name, apply=execute)
        if args.allow_unmanaged:
            replay_args += ["--allow-unmanaged"]
        event(
            "execution",
            apply=execute,
            target={"provider_url": provider.base},
            **replay(replay_args),
        )
        if execute and summary["actions"]:
            show(
                undeploy_model(
                    provider,
                    args.name,
                    allow_unmanaged=args.allow_unmanaged,
                    expected_version=summary["resource_version"],
                ),
                args.output,
            )
        elif execute:
            show(
                {**summary, "status": "catalog-entry-absent", "completed_actions": []}, args.output
            )
        elif args.output != "json":
            print("Preview only. Re-run with --apply to undeploy.")
