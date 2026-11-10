# Public API compatibility audit — 2026-11-10

The initial audit identified compatibility concerns without changing utilities or
live resources. The organization finding below was subsequently corrected and
its erroneous tooling dependency removed. This audit compares the public-facing CPA and tenant APIs
used by `ag`, plus the approved Keycloak reference-IdP exception. It does not propose
using internal APIs to bypass a missing public operation.

## Findings requiring attention

| Priority | Affected utilities | Finding | Recommended follow-up |
| --- | --- | --- | --- |
| Resolved tooling error | Organization member get/list and organization removal | CPA correctly excludes company directory membership. The tools incorrectly depended on `Tenants/ListMembers`. | Removed the member commands, provider call allowance and member check from organization removal. Directory users/groups remain in the independent IdP. |
| High | API-key list/get and create/remove name resolution | Latest MaaS key search can return keys belonging to other users in subscriptions administered by the caller. Our search sends only pagination and assumes the results contain the current user's keys. | Separate self-service key inventory from organization administration. Preserve current own-key semantics using the backend's verified username filter; keep receipt checks and pagination. Validate the identity-to-key-username mapping before implementing. |
| Medium | API-key creation with direct end-user bearer authentication | `/v1/subscriptions` includes administered subscriptions that the caller cannot necessarily use for personal inference/key creation. Our direct-token selector offers every returned subscription. | Exclude admin-only entries from personal key choices; retain owner-only entries with omitted roles and owner/admin overlap. Mirror the existing browser BFF's owner-view filtering. |
| Optional | Provider model table | Provider status now separates deployment state, MaaS availability and per-ingress details; the table only displays phase. Full JSON already preserves these fields. | Consider compact deployment/access columns. No request-contract fix is required. |

The original member call returned HTTP 404 against the deployed CPA endpoint;
that is expected platform behavior, not a platform blocker. The two key
findings are confirmed mismatches against latest upstream source contracts; this
audit did not establish whether the running MaaS image includes those exact
commits. These are semantic changes, not renamed URLs or malformed JSON payloads.

## API-key search scope

`TenantAPI.keys()` posts to `/api-keys/search` with only a pagination object.
Both key catalog commands and lifecycle name matching consume this unfiltered
inventory. The documented utility scope is the selected user's own keys, while
upstream now permits a verified organization administrator to search across users
in the union of administered subscriptions when the subscription filter is absent.

Consequences include another user's same-named key making personal creation fail
ownership checks or appear ambiguous, and list/get exposing broader administrative
inventory than the utility documents. Local ownership receipts still prevent
unowned keys from being revoked; this finding does not show a receipt bypass.
The public API's broader visibility is authorized backend behavior.

The browser BFF forwards the search request to MaaS without adding a self-user
filter, so browser-backed commands are affected as well as direct-token commands
when the upstream server has the newer behavior.

Sources:

- [Scope change #1837, merged November 5](https://github.com/opendatahub-io/models-as-a-service/commit/9c94d84ce5c071dca075b9eece629371d35aa1e8).
- [Current MaaS search contract](https://github.com/opendatahub-io/models-as-a-service/blob/8d30ae9adcda2a9cddc5c33b3a3121037c72a851/maas-api/openapi3.yaml#L367).
- [Current search handler and self-service scope](https://github.com/opendatahub-io/models-as-a-service/blob/8d30ae9adcda2a9cddc5c33b3a3121037c72a851/maas-api/internal/api_keys/handler.go#L984).
- [Browser BFF search forwarding](https://github.com/opendatahub-io/odh-dashboard/blob/e44cbeb2499d5f0084163fcc373684980eb17217/packages/maas/bff/internal/api/api_keys_handlers.go#L166).
- Local callers: `src/ai_grid_e2e/tenant.py`, `api_key_cli.py`, `key_catalog_cli.py`.

## Personal key subscription choices

The MaaS public contract distinguishes owner access from administrative inventory:
owner-only entries omit `roles`, admin-only entries carry `["admin"]`, and overlap
carries `["owner", "admin"]`. Admin-only inventory can include Pending/Failed
subscriptions and models the caller cannot use for inference. Personal key creation
still requires owner entitlement; administration is not authority to mint a key on
behalf of an end user.

The browser BFF already filters its `/subscriptions` response for this personal
view. Our browser path uses that response and remains aligned. Direct bearer-token
creation uses raw `/maas-api/v1/subscriptions`, extracts all names and applies no
owner/admin distinction. Tenant-admin subscription inventory should continue to
show administered subscriptions; only the personal key selector needs narrowing.

Sources:

- [MaaS subscription relationship and key creation contracts](https://github.com/opendatahub-io/models-as-a-service/blob/8d30ae9adcda2a9cddc5c33b3a3121037c72a851/maas-api/openapi3.yaml#L701).
- [Browser owner-view filter](https://github.com/opendatahub-io/odh-dashboard/blob/e44cbeb2499d5f0084163fcc373684980eb17217/packages/maas/bff/internal/repositories/subscriptions_my.go#L9).
- [Browser subscriptions handler](https://github.com/opendatahub-io/odh-dashboard/blob/e44cbeb2499d5f0084163fcc373684980eb17217/packages/maas/bff/internal/api/api_keys_handlers.go#L39).
- Local callers: `src/ai_grid_e2e/api_key_cli.py:execute`, `tenant.py:subscriptions`.

## Compatible surfaces and reviewed limits

| Surface | Assessment |
| --- | --- |
| CPA model, subscription, organization lifecycle and patch APIs | No required request/response migration identified. See the [provider audit](provider-api-audit-2026-11-10.md) for exact contracts and the member exception. |
| CPA cluster inventory and placement | Current `ListPlacementClusters` and cluster List/Get/Update contracts match the utilities. |
| CPA usage/Perses | Current configuration, datasource discovery and GET query relay paths match. No usage-query migration identified. |
| Browser tenant model discovery | The recently corrected `/maas-portal/gen-ai/api/v1/aaa/models?sources=maas` still matches current `main`, including its MaaS-only envelope and status mapping. |
| Direct tenant model discovery | `/maas-api/v1/models` remains supported with the OpenAI-style model list. |
| Tenant-admin subscription reads | Browser `/admin-subscriptions` and direct `/subscriptions` plus admin-role filtering remain valid. This is distinct from personal key eligibility. |
| Key create/get/revoke/config and pagination | Existing methods, paths, `expiresIn`, one-time `key`, metadata/status and `has_more` remain valid. Scope semantics need the changes above. |
| Inference | No protocol change identified for the existing API-key-authenticated `/v1/chat/completions` helper. No new inference request was executed; successful generation/streaming is not established by this audit. |
| Keycloak reference directory | Deployed image remains `26.8.0`. Its published Admin REST schema retains the realm/client/mapper/role/user/group/reset-password operations used here. No endpoint migration identified; this does not establish live onboarding success or compatibility with arbitrary customer IdPs. |

Additional primary sources:

- [Current browser model handler](https://github.com/opendatahub-io/odh-dashboard/blob/e44cbeb2499d5f0084163fcc373684980eb17217/packages/gen-ai/bff/internal/api/aaa_models_handler.go).
- [Current browser API route names](https://github.com/opendatahub-io/odh-dashboard/blob/e44cbeb2499d5f0084163fcc373684980eb17217/packages/maas/bff/internal/constants/api_routes.go).
- [Current direct model handler](https://github.com/opendatahub-io/models-as-a-service/blob/8d30ae9adcda2a9cddc5c33b3a3121037c72a851/maas-api/internal/handlers/models.go).
- [Current key request/metadata types](https://github.com/opendatahub-io/models-as-a-service/blob/8d30ae9adcda2a9cddc5c33b3a3121037c72a851/maas-api/internal/api_keys/handler.go#L567).
- [Keycloak 26.8.0 published Admin REST schema](https://www.keycloak.org/docs-api/26.8.0/rest-api/openapi.json).

## Version evidence and validation scope

CPA backend `9a449bb659163e82d4884c83c30d7b53d8b48276` and console
`850ced5accab0188f0725245b40b6dfa2dbc44c3` match their latest upstream main
revisions at inspection; see the provider report for deployment/source attribution.

Latest tenant sources inspected:

- `odh-dashboard`: `e44cbeb2499d5f0084163fcc373684980eb17217`.
- `models-as-a-service`: `8d30ae9adcda2a9cddc5c33b3a3121037c72a851`.

Ingress deployment image references read with explicit-context `oc get`:

- Portal BFF: `registry.redhat.io/rhoai/odh-core-bff-rhel9@sha256:8253f870a8c3cae091501578cc6a27bf2f78f611a6193e78cf242e65e7c07238`.
- MaaS API: `registry.redhat.io/rhoai/odh-maas-api-rhel9@sha256:7f037f01cbd4b589b8826d43e5d07a232571b5ace7070c6a82a5712eac948d49`.
- Keycloak on hub: `quay.io/keycloak/keycloak:26.8.0`.

Image digests alone do not identify a source commit. Tenant image-to-source mapping
remains unverified. No credentials, tokens, API-key values or response bodies were
captured in this report. No resource mutations or inference traffic were issued.
The initial research ran no implementation tests. The later organization-boundary
correction has separate focused tests for CPA-only deletion, retained subscription
guards, rejected member calls and removed CLI commands. It does not establish
live deletion or end-to-end identity acceptance.
