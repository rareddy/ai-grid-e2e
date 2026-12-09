# Python

The CLI is a thin layer over a Python library; pytest suites call the same functions.
Connections take settings from the same `.config/ai-grid.yaml`. Library calls never
prompt and have no preview step: `plan_*` returns what would change, `apply_*` does it.

## Load the environment

```python
from pathlib import Path
from ai_grid_e2e.environment import load_environment

env = load_environment(Path(".config/ai-grid.yaml"))          # current-context
env = load_environment(Path(".config/ai-grid.yaml"), "staging")  # another context
```

## Provider admin

```python
from ai_grid_e2e.provider_access import ProviderOverrides, open_provider

with open_provider(env) as provider:
    models = provider.items("Models")
    organizations = provider.items("Tenants")

# A configured provider.identities entry (for negative tests):
with open_provider(env, ProviderOverrides(identity="unauthorized")) as provider:
    ...
```

### Organization

```python
from ai_grid_e2e.organizations import OrganizationOptions, apply_organization, organization_receipts
from ai_grid_e2e.private_files import state_root

with open_provider(env) as provider:
    receipts = organization_receipts(state_root() / "organizations", provider.base)
    org = apply_organization(provider, receipts, OrganizationOptions("acme-corp", ("acme.corp",)))
```

### Model

```python
from ai_grid_e2e.models import ModelOptions, apply_model

with open_provider(env) as provider:
    apply_model(provider, ModelOptions(
        "acme-smollm2", "hf://HuggingFaceTB/SmolLM2-135M-Instruct", ("inference-east",),
        base_refs=("v3-6-0-kserve-config-llm-template-cpu",),
    ))
```

### Subscription

```python
from ai_grid_e2e.subscriptions import SubscriptionOptions, apply_subscription

with open_provider(env) as provider:
    sub = apply_subscription(provider, SubscriptionOptions(
        "acme-standard", "acme-corp", groups=["users"],
        models=("acme-smollm2",), token_limit=10000, window="1m",
    ))
```

## Keycloak admin (company realm and users)

```python
import os
from ai_grid_e2e.directory_access import DirectoryOverrides, open_directory
from ai_grid_e2e.keycloak.inventory import list_users
from ai_grid_e2e.keycloak.users import UserOptions, apply_user

with open_directory(env, DirectoryOverrides()) as (kc, warnings):
    apply_user(kc, UserOptions("acme-corp", "alice", email="alice@acme.corp",
                               groups=("admins", "users")),  # admins grants the role
               password=os.environ["ACME_ALICE_PASSWORD"])
    users = list_users(kc, "acme-corp")
```

Realm with its hub broker Secret and IdP file (what `ag create realm` does):

```python
from pathlib import Path
from ai_grid_e2e.broker_secrets import open_broker_secret, secret_name
from ai_grid_e2e.keycloak.company import apply_company_realm, remove_company_realm
from ai_grid_e2e.keycloak.realm import RealmOptions

with open_directory(env, DirectoryOverrides()) as (kc, _), \
        open_broker_secret(env, secret_name("acme-corp")) as hub:
    targets = {"broker_secret": hub, "idp_file": Path(".config/idp/acme-corp.json")}
    apply_company_realm(kc, RealmOptions("acme-corp"), **targets)
    # after removing the organization:
    remove_company_realm(kc, "acme-corp", **targets)
```

## Tenant user

Unlike the CLI, the library signs in by itself, so a test can use the users it just
created:

```python
from ai_grid_e2e.tenant_access import TenantOverrides, open_tenant

alice = TenantOverrides(username="alice@acme.corp", password_env="ACME_ALICE_PASSWORD",
                        ephemeral=True)          # fresh browser, closed afterwards
with open_tenant(env, alice) as api:
    models = api.models()
    keys = api.keys()
    subs = api.subscription_views()
```

Use `TenantOverrides(identity="acme-alice")` for a `tenant.identities` entry, or
`session="acme-alice"` to reuse a session signed in with `ag login`.

### API key and inference

```python
from pathlib import Path
from ai_grid_e2e.api_keys import key_receipts, mint
from ai_grid_e2e.connections import http_client, tls_context
from ai_grid_e2e.inference import build_chat_request, chat, endpoint_url

with open_tenant(env, alice) as api:
    with key_receipts(api, Path(".state/api-keys")).locked() as receipts:
        mint(api, receipts, {"name": "alice-key", "subscription": SUB_ID,
                             "expiresIn": "1h", "description": ""}, Path(".secrets/alice.key"))

key = Path(".secrets/alice.key").read_text().strip()
gateway = env.tenant["url"]
body = build_chat_request("acme-smollm2", {"messages": [{"role": "user", "content": "Hi"}]})
with http_client(verify=tls_context(None, label="tenant")) as http:
    for response in chat(http, endpoint_url(gateway, gateway), key, body):
        print(response["choices"][0]["message"]["content"])
```

## Usage

```python
from ai_grid_e2e.usage import Usage, Window

with open_provider(env) as provider:
    usage = Usage.discover(provider, environment=env)
    window = Window.resolve("1h", None, None)
    totals = usage.summary(window, {}, ["model"])
    records, truncated = usage.logs(window, {}, 20)
```

## Raw API calls for negative tests

`Provider.request_raw`, `TenantAPI.request_raw` and `inference.request_raw` return the
HTTP status and body without raising, for checking denials:

```python
import httpx
from ai_grid_e2e.provider import Provider

with httpx.Client(base_url=provider_url, verify=ca_file, timeout=30) as http:
    response = Provider(http, token).request_raw("Models", "List", {"offset": 0, "limit": 100})
    assert response.status_code == 200
```
