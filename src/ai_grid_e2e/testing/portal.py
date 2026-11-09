"""Tenant UI actions for T-UI-03; selectors checked against dashboard 806ff64.

This module requires the ui extra. API utilities continue using their existing clients.
"""

import re

from playwright.sync_api import Page, Response, expect

from ai_grid_e2e.errors import AgError
from ai_grid_e2e.inference import endpoint_url
from ai_grid_e2e.testing.resources import CreatedKey, OwnedTestKey


class TenantPortal:
    def __init__(self, page: Page, gateway: str) -> None:
        self.page = page
        self.gateway = gateway

    def show_model(self, model_id: str, search_name: str) -> None:
        """Discover M1 through the UI, including its displayed ready status."""
        self.page.goto(self.gateway + "/maas-portal/maas/models", wait_until="domcontentloaded")
        expect(self.page.get_by_role("heading", name="Model endpoints", exact=True)).to_be_visible()
        search = self.page.get_by_placeholder("Filter by name...", exact=True)
        # The product's Name filter searches model_name, not model_id. Keeping
        # its visible name separate also avoids assuming M1 is on the first page.
        search.fill(search_name)
        search.press("Enter")
        model = self.page.get_by_test_id("model-id-text").filter(
            has_text=re.compile("^" + re.escape(model_id) + "$")
        )
        expect(model).to_have_count(1)
        row = self.page.get_by_role("row").filter(has=model)
        expect(row.get_by_text("Ready", exact=True)).to_be_visible()

    def create_key(self, owned: OwnedTestKey) -> CreatedKey:
        """Create through UI, record the response ID, then read the displayed secret."""
        self.page.goto(
            self.gateway + "/maas-portal/maas/keys-and-subs", wait_until="domcontentloaded"
        )
        self.page.get_by_test_id("create-api-key-button").click()
        dialog = self.page.get_by_role("dialog", name="Create API key", exact=True)
        expect(dialog).to_be_visible()
        dialog.get_by_test_id("api-key-name-input").fill(owned.name)
        dialog.get_by_test_id("api-key-description-input").fill(owned.description)
        subscription = dialog.get_by_test_id("api-key-subscription-toggle").get_by_role("combobox")
        subscription.fill(owned.subscription)
        self.page.get_by_test_id(f"api-key-subscription-option-{owned.subscription}").click()
        dialog.get_by_test_id("api-key-expiration-mode-toggle").click()
        self.page.get_by_test_id("api-key-expiration-mode-after").click()
        dialog.get_by_test_id("api-key-expiration-after-days-input").fill("1")

        def is_creation(response: Response) -> bool:
            return (
                response.url == owned.api.base + "/api-keys" and response.request.method == "POST"
            )

        owned.begin()
        with self.page.expect_response(is_creation) as pending:
            dialog.get_by_test_id("submit-create-api-key-button").click()
        response = pending.value
        if not response.ok:
            raise AgError(f"Portal key creation returned HTTP {response.status}; body omitted.")
        payload = response.json()
        # The BFF wraps its native creation result in data. Never use its secret:
        # the smoke must demonstrate that the user receives the key through the UI.
        result = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(result, dict) or not isinstance(result.get("id"), str):
            raise AgError("Portal creation response has no key ID for ownership tracking.")
        key_id = result["id"]
        owned.record_created(key_id)

        created = self.page.get_by_role("dialog", name="API key created", exact=True)
        expect(created.get_by_test_id("api-key-created-alert")).to_be_visible()
        expect(created.get_by_test_id("api-key-display-name")).to_have_text(owned.name)
        created.get_by_test_id("api-key-display-subscription").get_by_role("button").click()
        # PatternFly ClipboardCopy has no input test ID; scope its textbox to the
        # product's stable copy-component test ID.
        subscription_id = self.page.get_by_test_id("api-key-subscription-id-copy")
        expect(subscription_id.get_by_role("textbox")).to_have_value(owned.subscription)
        self.page.keyboard.press("Escape")
        created.get_by_role("button", name="Show API key", exact=True).click()
        expect(created.get_by_role("button", name="Hide API key", exact=True)).to_be_visible()
        owned.save_ui_secret(
            created.get_by_role("textbox", name="API key", exact=True).input_value()
        )

        created.get_by_role("button", name="Access details", exact=True).click()
        endpoint = endpoint_url(
            self.gateway, created.get_by_role("textbox", name="Base URL", exact=True).input_value()
        )
        created.get_by_test_id("api-key-copied-acknowledgement").check()
        created.get_by_test_id("close-api-key-button").click()
        expect(created).to_have_count(0)
        expect(self.page.get_by_role("textbox", name="API key", exact=True)).to_have_count(0)
        return CreatedKey(key_id, owned.name, owned.secret_file, endpoint)
