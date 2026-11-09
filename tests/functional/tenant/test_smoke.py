"""Functional counterpart of T-UI-03 smoke steps 1-5; not portal UI acceptance."""

import pytest

from ai_grid_e2e.testing import assertions as check
from ai_grid_e2e.testing.resources import query_model
from ai_grid_e2e.testing.steps import step

pytestmark = [pytest.mark.p0, pytest.mark.api, pytest.mark.smoke, pytest.mark.live]


def test_tenant_key_and_inference(
    smoke_inputs, tenant_session, smoke_target, owned_test_key, inference_http
):
    """T-UI-03 functional subset | RHAI-17180 | U-T-A1 | P0 Auto.

    Shared fixtures sign in and verify the configured subject, eligible subscription
    and ready M1. UI discovery/key creation, usage and spoke attribution are not covered.
    """
    with step("Create a tenant API key using the existing mint utility"):
        key = owned_test_key.create()
        check.active_key(
            tenant_session.api.key(key.id),
            name=key.name,
            subscription=smoke_inputs.inputs.subscription,
        )
    with step("Run one API-key-authenticated inference request through Grid"):
        responses, evidence = query_model(
            inference_http, smoke_target.endpoint, key, smoke_inputs.inputs.model
        )
        check.successful_chat(responses, evidence)
