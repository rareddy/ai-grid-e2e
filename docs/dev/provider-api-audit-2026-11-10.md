# Provider API compatibility audit — 2026-11-10

Scope: public CPA Connect endpoints and the authenticated CPA Perses relay used by
this repository. The initial audit changed no utilities or live resources. The organization
boundary finding was subsequently corrected and the invalid tooling dependency removed.

## Versions checked

The hub deployment `ai-grid-provider-console/ai-grid-provider-console` declares:

| Component | Deployed source revision | Upstream `main` at inspection |
| --- | --- | --- |
| Provider backend | `9a449bb659163e82d4884c83c30d7b53d8b48276` | Same revision |
| Provider console | `850ced5accab0188f0725245b40b6dfa2dbc44c3` | Same revision |

Deployment images were read with `oc get deployment`; tags include the above Git
revisions and immutable image digests. Upstream identities were independently read
from the GitHub commit API on 2026-11-10. These tags associate images with source;
the binaries were not independently attested. There is no newer upstream-only CPA
revision to migrate to at this inspection.

Sources: [backend main commit](https://github.com/ai-grid-cloud/ai-grid-provider-backend/commit/9a449bb659163e82d4884c83c30d7b53d8b48276),
[console main commit](https://github.com/ai-grid-cloud/ai-grid-provider-console/commit/850ced5accab0188f0725245b40b6dfa2dbc44c3).

## Findings

### 1. CPA directory-member calls were a tooling error (resolved)

CPA correctly does not expose the company's directory membership. Users/groups
belong to the external IdP; their lifecycle is independent of the CPA organization.
The backend has `Tenants/ListMembers`, but the public console intentionally excludes
it. Its comment says the provider should not see a company's internal members.
No additional member-list or dependency API is required to implement organization
removal within this agreed boundary.

The original audit reproduced HTTP 404 with the then-present
`ag list organization-members acme-corp -o json` command. Calling that API and
requiring it in the organization-deletion preflight were errors in this tooling,
not blockers in the platform. The earlier recommendation to request a platform
safe-delete/dependency API was based on that incorrect assumption and is withdrawn.

The correction removes the member-list commands, the provider's `ListMembers`
allowance and the member preflight. Organization removal retains subscription,
ownership, protection, positive-version and exact-confirmation checks. It uses
CPA to delete the Grid organization and recorded IdP connection while preserving
the upstream company realm, users, groups, broker client and externally managed
Secret. Directory user/group removal likewise preserves the CPA organization.

Sources:

- [Console relay allowlist and intentional exclusion](https://github.com/ai-grid-cloud/ai-grid-provider-console/blob/850ced5accab0188f0725245b40b6dfa2dbc44c3/bff/internal/relay/relay.go#L56-L87).
- [Backend Delete implementation](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/9a449bb659163e82d4884c83c30d7b53d8b48276/internal/servers/tenants_server.go#L452-L515).
- User decision recorded in `AGENTS.md`: organization and customer-directory
  lifecycle are independent, and directory membership does not block organization removal.

### 2. Provider model status has expanded; table output uses only the older phase

**Recommended improvement; no broken request contract.**

Since the older backend revision cited by the former model guide (`064ebd3`), model status
has gained separate rollout `state`, deployment health `deployment`, MaaS access
availability `maas`, per-ingress reports and richer per-cluster diagnostics. The
existing `phase` remains valid and combines deployment with MaaS-related status.
The CLI's provider model table still prints only `PHASE` and artifact. JSON output
already preserves every native status field.

For clearer diagnosis, a later change can show compact `state` and `maas` columns
with unknown handling for older servers; retain phase in full JSON. Do not replace
phase-based E2E assertions blindly: phase and deployment state have different
semantics. This is an additive response evolution, not an API migration blocker.

Sources:

- [Model status definitions](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/9a449bb659163e82d4884c83c30d7b53d8b48276/proto/ai_grid/v1/model_type.proto#L242).
- [Changes since the documented older revision](https://github.com/ai-grid-cloud/ai-grid-provider-backend/compare/064ebd3699e6fff1613670ba4000ff2a343d5bdc...9a449bb659163e82d4884c83c30d7b53d8b48276).
- Local rendering: `src/ai_grid_e2e/catalog_cli.py:print_catalog`.

## Compatible surfaces

These are source-contract checks, not successful live mutation results.

| Utilities / calls | Assessment |
| --- | --- |
| Provider model List/Get/Create/Update/Delete | Existing Connect procedure paths and request envelopes remain valid. `resourceVersion` deletion and explicit field masks match the current contract. |
| Placement discovery | Already uses `Models/ListPlacementClusters`; deprecated `ListLocations` is not used. Eligibility remains dynamically enforced by CPA. |
| Subscription List/Get/Create/Update/Delete | Compatible names/envelopes. The tool uses `resourceVersion`, verifies the managed policy in Get's `authPolicies`, handles enriched `modelId`, and leaves model namespace empty on writes as required. |
| Organization List/Get/Create/Update/Delete | Supported through console relay. Current OIDC `identityProvider`/Secret-reference fields are already implemented. Existing IdP immutability and organization version pinning agree with current contract. |
| Cluster List/Get/Update | Supported through console relay. The utility does not expose blocked Cluster Create/Delete operations. Its restricted metadata patches preserve non-Grid fields and use optimistic locking. |
| Usage config/discovery/query | `/api/v1/config`, project datasource discovery and Loki `query`/`query_range` paths remain explicitly allowed by the console relay. Calls stay GET-only and use the provider identity. |

Contract sources:

- [Models service](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/9a449bb659163e82d4884c83c30d7b53d8b48276/proto/ai_grid/v1/models_service.proto).
- [Subscriptions service](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/9a449bb659163e82d4884c83c30d7b53d8b48276/proto/ai_grid/v1/subscriptions_service.proto)
  and [subscription types](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/9a449bb659163e82d4884c83c30d7b53d8b48276/proto/ai_grid/v1/subscription_type.proto).
- [Tenant service](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/9a449bb659163e82d4884c83c30d7b53d8b48276/proto/ai_grid/v1/tenants_service.proto)
  and [OIDC/tenant types](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/9a449bb659163e82d4884c83c30d7b53d8b48276/proto/ai_grid/v1/tenant_type.proto).
- [Cluster service](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/9a449bb659163e82d4884c83c30d7b53d8b48276/proto/ai_grid/v1/clusters_service.proto).
- [Perses allowed paths](https://github.com/ai-grid-cloud/ai-grid-provider-console/blob/850ced5accab0188f0725245b40b6dfa2dbc44c3/bff/internal/perses/perses.go#L313-L330)
  and [configuration response](https://github.com/ai-grid-cloud/ai-grid-provider-console/blob/850ced5accab0188f0725245b40b6dfa2dbc44c3/bff/internal/api/configinfo.go).

## Limits and follow-up

No Create/Update/Delete or inference requests were executed for this audit. Source
compatibility does not establish reconciliation, tenant authorization or cleanup
convergence. The original unsupported CPA membership call was reproduced live and has since
been removed from the tools; remaining rows are contract comparisons. An implementation should update the stale backend
version notes in the affected guides when behavior/docs are next changed.
