"""T-UI-03 / RHAI-17180, first smoke: actual portal actions and real inference."""

import pytest

from ai_grid_e2e.testing import assertions as check
from ai_grid_e2e.testing.resources import query_model
from ai_grid_e2e.testing.steps import step

pytestmark = [
    pytest.mark.p0,
    pytest.mark.ui,
    pytest.mark.api,
    pytest.mark.smoke,
    pytest.mark.live,
]


def test_tenant_portal_key_and_inference(
    smoke_inputs, tenant_session, smoke_target, owned_test_key, inference_http
):
    """T-UI-03 smoke steps 1-5 | RHAI-17180 | U-T-A1 | P0 Auto.

    Login uses the shared Keycloak page helper in a fresh browser context. M1
    discovery and key creation use reusable portal helpers. Full-case usage/spoke
    attribution remains separate; passing this subset does not complete T-UI-03.
    """
    with step("Find the entitled, ready M1 in the tenant portal"):
        tenant_session.portal.show_model(
            smoke_inputs.inputs.model, smoke_inputs.inputs.model_search_name
        )
    with step("Create a key in the portal and collect its one-time secret"):
        key = tenant_session.portal.create_key(owned_test_key)
        check.active_key(
            tenant_session.api.key(key.id),
            name=key.name,
            subscription=smoke_inputs.inputs.subscription,
        )
    with step("Use the endpoint displayed in the portal for real inference"):
        responses, evidence = query_model(
            inference_http, key.endpoint, key, smoke_inputs.inputs.model
        )
        check.successful_chat(responses, evidence)
