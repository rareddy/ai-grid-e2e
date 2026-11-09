"""Discover the Keycloak Route and optional bootstrap credentials using oc reads."""

import base64

from ai_grid_e2e.cluster_discovery import current_context as current_context
from ai_grid_e2e.cluster_discovery import discover_url as discover_url
from ai_grid_e2e.cluster_discovery import get as get
from ai_grid_e2e.cluster_discovery import oc as oc
from ai_grid_e2e.errors import AgError


def bootstrap_credentials(
    context: str,
    namespace: str,
    secret: str,
    kubeconfig: str | None = None,
) -> tuple[str, str]:
    data = get(context, namespace, "secret", secret, kubeconfig).get("data", {})
    try:
        username, password = [
            base64.b64decode(data[key], validate=True).decode()
            for key in ("KC_BOOTSTRAP_ADMIN_USERNAME", "KC_BOOTSTRAP_ADMIN_PASSWORD")
        ]
        if not username or not password:
            raise ValueError()
        return username, password
    except (KeyError, ValueError, UnicodeError, TypeError):
        raise AgError(
            "Bootstrap Secret lacks valid KC_BOOTSTRAP_ADMIN_USERNAME/PASSWORD values."
        ) from None


def startup_warning(
    context: str,
    namespace: str,
    deployment: str,
    kubeconfig: str | None = None,
) -> str | None:
    try:
        resource = get(context, namespace, "deployment", deployment, kubeconfig)
        containers = resource["spec"]["template"]["spec"]["containers"]
        startup = " ".join(
            str(value)
            for container in containers
            for value in [*container.get("command", []), *container.get("args", [])]
        )
    except (AgError, KeyError, TypeError):
        return "Could not inspect startup imports; verify realm persistence separately."
    if "import" in startup and ("--override true" in startup or "--override=true" in startup):
        return "Startup uses import --override true: broker setup may be replaced on restart."
    return None
