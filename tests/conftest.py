"""Live-suite fixture composition; offline unit tests never request these fixtures."""

import importlib
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from ai_grid_e2e.audit import Audit, active, event
from ai_grid_e2e.errors import AgError
from ai_grid_e2e.inference import endpoint_url
from ai_grid_e2e.policy import protection_scope
from ai_grid_e2e.testing import assertions as check
from ai_grid_e2e.testing.config import TenantSmokeConfig
from ai_grid_e2e.testing.resources import OwnedTestKey, inference_client
from ai_grid_e2e.testing.steps import step


def pytest_addoption(parser):
    group = parser.getgroup("ai-grid-live")
    group.addoption(
        "--run-live",
        action="store_true",
        default=False,
        help="Opt into real Grid requests and creation/revocation of a test-owned API key",
    )
    group.addoption(
        "--smoke-config",
        type=Path,
        default=Path(".config/tenant-smoke.yaml"),
        help="Scenario inputs referencing the common environment and named tenant identity",
    )


@pytest.fixture
def smoke_inputs(request):
    if not request.config.getoption("--run-live"):
        pytest.skip("Live smoke requires --run-live and a prepared deployed Grid.")
    # Login and one-time key material must never enter automatic failure artifacts.
    if request.config.getoption("showlocals", default=False) or any(
        request.config.getoption(option, default="off") != "off"
        for option in ("tracing", "video", "screenshot")
    ):
        pytest.fail(
            "Live smoke requires traces, video, screenshots and --showlocals disabled.",
            pytrace=False,
        )
    try:
        inputs = TenantSmokeConfig.load(request.config.getoption("--smoke-config"))
        config = inputs.connection_settings()
    except AgError as error:
        request.node.user_properties.append(("outcome", "blocked"))
        pytest.fail(f"BLOCKED prerequisite: {error}", pytrace=False)
    request.node.user_properties.extend(
        [
            ("case_id", "T-UI-03"),
            ("jira", "RHAI-17180"),
            ("persona", "U-T-A1"),
            ("priority", "P0"),
            ("automation", "Auto"),
            (
                "coverage",
                "UI smoke steps 1-5"
                if request.node.get_closest_marker("ui")
                else "Functional/API subset; UI steps not covered",
            ),
            ("environment_notes", inputs.notes),
        ]
    )
    return SimpleNamespace(inputs=inputs, connection=config)


@pytest.fixture
def smoke_audit(smoke_inputs, request):
    run_id = f"smoke-{datetime.now(UTC):%Y%m%dT%H%M%S}-{uuid4().hex[:12]}"
    audit = Audit()
    token = active.set(audit)
    request.node.user_properties.append(("run_id", run_id))
    try:
        event(
            "smoke_start",
            run_id=run_id,
            case_id="T-UI-03",
            jira="RHAI-17180",
            persona="U-T-A1",
            test=request.node.nodeid,
            environment_context=smoke_inputs.connection.get("environment_scope"),
            notes=smoke_inputs.inputs.notes,
        )
        with protection_scope(smoke_inputs.connection["protections"]):
            yield run_id
    finally:
        try:
            event("smoke_end", run_id=run_id)
        finally:
            active.reset(token)
            audit.close()


@pytest.fixture
def tenant_session(smoke_inputs, smoke_audit, request):
    """Use the existing shared login functions with fresh per-test tenant contexts."""
    from ai_grid_e2e.tenant_auth import user_connection

    config = smoke_inputs.connection
    is_ui = bool(request.node.get_closest_marker("ui"))
    if not is_ui:
        with ExitStack() as stack:
            with step("Sign in as the configured tenant user"):
                api = stack.enter_context(user_connection(config, interactive=False))
            yield SimpleNamespace(api=api, portal=None)
        return

    # Request the optional pytest-playwright browser only after explicit opt-in
    # and credential checks, so ordinary pytest collection needs no browser binary.
    try:
        importlib.import_module("playwright.sync_api")
    except ImportError:
        pytest.fail("BLOCKED prerequisite: install the ui extra for browser smoke.", pytrace=False)
    from ai_grid_e2e.browser_login import automatic_login, navigate_login
    from ai_grid_e2e.network import NetworkPolicy
    from ai_grid_e2e.tenant import TenantAPI
    from ai_grid_e2e.tenant_auth import browser_credentials
    from ai_grid_e2e.testing.portal import TenantPortal

    proxy = NetworkPolicy.resolve(config.get("network")).browser_proxy()
    runtime = request.getfixturevalue("playwright")
    with step("Launch the configured browser for the UI smoke"):
        browser = runtime.chromium.launch(
            headless=not request.config.getoption("headed", default=False),
            **({"proxy": proxy} if proxy else {}),
            **({"channel": "chrome"} if config.get("browser", "chrome") == "chrome" else {}),
        )
    context = None
    try:
        context = browser.new_context(ignore_https_errors=False)
        page = context.new_page()
        page.set_default_timeout(30000)
        page.set_default_navigation_timeout(30000)
        api = TenantAPI(context.request, config["url"], portal=True)
        with step("Sign in through the tenant portal as U-T-A1"):
            credentials = browser_credentials(config)
            try:
                navigate_login(page, config["url"], credentials=credentials, timeout=300000)
                automatic_login(page, api, credentials, timeout=300)
            finally:
                if credentials:
                    credentials.clear()
        yield SimpleNamespace(api=api, portal=TenantPortal(page, config["url"]))
    finally:
        try:
            if context is not None:
                context.close()
        finally:
            browser.close()


@pytest.fixture
def smoke_target(smoke_inputs, tenant_session, request):
    """Read-only preflight; a missing prerequisite is a nonzero setup error."""
    api, inputs = tenant_session.api, smoke_inputs.inputs
    try:
        with step("Check smoke prerequisites using the tenant's API scope"):
            check.tenant_identity(api.identity, inputs.expected_subject)
            model = check.available_model(api.models(), inputs.model)
            check.eligible_subscription(api.subscriptions(), inputs.subscription)
            limits = api.request("GET", "/api-keys-config" if api.portal else "/api-keys/config")
            if (
                not isinstance(limits, dict)
                or type(limits.get("max_expiration_days")) is not int
                or limits["max_expiration_days"] < 0
            ):
                raise AgError("Cannot confirm that one-day test keys are supported.")
            endpoint = endpoint_url(api.origin, model["url"])
    except AgError as error:
        request.node.user_properties.append(("outcome", "blocked"))
        pytest.fail(f"BLOCKED prerequisite: {error}", pytrace=False)
    return SimpleNamespace(endpoint=endpoint)


@pytest.fixture
def owned_test_key(tenant_session, smoke_audit, smoke_inputs, smoke_target):
    owned = OwnedTestKey(tenant_session.api, smoke_audit, smoke_inputs.inputs.subscription)
    try:
        yield owned
    finally:
        with step("Revoke this run's API key and verify revocation readback"):
            owned.cleanup()


@pytest.fixture
def inference_http(smoke_inputs):
    with inference_client(smoke_inputs.connection) as http:
        yield http
