# Security contract update: November 6, 2026

Current utility boundary (November 8): organization lifecycle now uses CPA only.
Broker clients/client Secrets are external prerequisites; CPA owns the shared IdP
and its mappings. Subscription organization lookup uses CPA, while read-only
Keycloak group discovery remains an explicitly approved exception. See
[organizations](../../cli/ag-create-organization.md) and [subscriptions](../../cli/ag-create-subscription.md). The dated
provisioning descriptions below record earlier implementations.

The November 7 update follows the [current Admin UI guide](../../../../ai-grid-work-notes/reference/keycloak-company-realm-admin-ui.md)
and local GitOps `nov4` at `1a88249`, incorporating upstream main through `6309914`.
New flat company provisioning uses native group membership and `saas-broker` client
roles, not company authorization attributes. The tool creates `users`/`admins` roles,
requires explicit email trust for new providers, marks reference-IdP user emails
verified during provisioning, and accepts bare flat token/API groups while verifying
organization-qualified internal policy subjects. Existing flat
attribute connections require explicit migration. The earlier findings below describe
the prior revision; internal policy qualification remains current as detailed below.
Validation is offline; no deployment, browser login or inference was performed.

The original review uses upstream source, not a live security acceptance run. The reference
is GitOps `main` at [`f366884ab50aeee1718fa1d788d1f56446e82bfd`](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/tree/f366884ab50aeee1718fa1d788d1f56446e82bfd).
[PR #161](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/pull/161) merged on
2026-11-06 at 15:21:47 UTC, merge commit
[`fb94daa3ba1c7575c6b0ce74a1dd12d57e036331`](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/commit/fb94daa3ba1c7575c6b0ce74a1dd12d57e036331).
Latest `main`, including changes beyond that PR, is the implementation reference.

## Identity claims and trust

The approved [shared OIDC ADR](https://github.com/opendatahub-io/architecture-decision-records/blob/0a44b299e93d13b7d45c761dcb4782ba4da78e00/architecture-decision-records/model-serving/ODH-ADR-MS-0007-ai-grid-shared-oidc-identity-contract.md)
replaces the old `https://redhat.com/maas/orgs` array with flat `org_id`, `org_name`,
and `roles` claims. A token represents one organization. `iss` plus `sub` identifies
a user; email is optional and is not the stable identifier. `groups` contains plain
names, with exact, case-sensitive comparison. The ADR rejects duplicate and empty
group names. MaaS qualifies names internally as `org_id/group_name` to prevent
cross-organization collisions.

The broker must mint organization identity from the trusted IdP binding. Tenant
IdPs supply access groups and organization roles, never their own organization ID.
The only MVP role granting administrative authority is `admins`. Unknown roles do
not grant authority; the GitOps examples still use `users` for an ordinary user.
An admin role does not broaden inference eligibility or replace subscriptions.
These are contract requirements, not evidence that the gateway or MaaS deployment
has passed the corresponding negative tests.

The pinned main [broker realm](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/blob/f366884ab50aeee1718fa1d788d1f56446e82bfd/apps/keycloak/base/manifests/realms/saas-realm.json)
implements the outgoing mappings:

| Keycloak broker attribute | Token claim | Cardinality |
| --- | --- | --- |
| `maas_groups` | `groups` | Multiple strings |
| `maas_org_id` | `org_id` | Single string |
| `maas_org_name` | `org_name` | Single string |
| `maas_roles` | `roles` | Multiple strings |

All four mappings enable ID-token, userinfo, and access-token claims. The broker
client remains configured through `KEYCLOAK_CLIENT_ID`, whose current generated
configuration is `tenant-demo`; this PR does not rename it. The existing access-token
audience and `token_use=access` mappers also remain. See the
[Secret template](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/blob/f366884ab50aeee1718fa1d788d1f56446e82bfd/apps/keycloak/base/manifests/secrets.yaml).

The [example company realm](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/blob/f366884ab50aeee1718fa1d788d1f56446e82bfd/apps/keycloak/components/examples/grid-tenant-1-idp-realm.json)
retains confidential client `saas-broker`, with the callback
`KEYCLOAK_URL/realms/saas/broker/IDP_ALIAS/endpoint`. It emits only `groups` and
`roles` from `maas_groups` and `maas_roles` into ID tokens and userinfo; their
access-token flags are false. User attributes contain plain groups and roles,
without `maas_orgs_json` or an organization-qualified group prefix.

The [example broker IdP mappings](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/blob/f366884ab50aeee1718fa1d788d1f56446e82bfd/apps/keycloak/components/examples/saas-realm.json)
use `oidc-user-attribute-idp-mapper` with FORCE to import `groups` and `roles`.
They use `hardcoded-attribute-idp-mapper` with FORCE, configuration keys `attribute`
and `attribute.value`, to assign broker attributes `maas_org_id` and `maas_org_name`.
A newly onboarded company must bind these to its actual created organization ID
and name, not either seeded example UUID. The seeded directory tree still has an
organization UUID parent; that directory path is not the wire group value.

## Provisioning and persistence

[Keycloak installation profiles](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/blob/f366884ab50aeee1718fa1d788d1f56446e82bfd/apps/keycloak/README.md)
now distinguish `overlays/core` (broker only, no sample organizations or IdPs) from
`overlays/default` (core plus examples). Utilities cannot depend on seeded company
realms, users, groups, or an existing organization mapper to infer the new contract.
They should inspect the configured shared client's effective claim mappings and
validate a complete, unambiguous contract before connecting a company.

The [Deployment](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/blob/f366884ab50aeee1718fa1d788d1f56446e82bfd/apps/keycloak/base/manifests/keycloak.yaml)
now runs `kc.sh import --override false`. Existing live realms are skipped during
startup import, so the GitOps update does not itself migrate old live claim mappings.
Runtime additions should survive restart with this Deployment, but a differently
configured live Deployment still needs inspection. The provider
[README](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/blob/f366884ab50aeee1718fa1d788d1f56446e82bfd/apps/console/README.md)
also documents persistence of its Keycloak user and console-created organizations.

For that reason, source compatibility and live-contract detection are separate.
A complete legacy deployment can retain its legacy behavior while updated
provisioning uses the flat contract on a complete flat deployment. A mixed contract,
conflicting upstream organization mapper, or incorrect broker organization binding
must stop provisioning rather than silently grant or rewrite access. Shared-realm
migration and existing-company repairs need a separately reviewed operation.

## Verified email and organization links

Main's seeded IdPs set `trustEmail: true`. The newly pinned backend does the same
when it creates an organization IdP. Its
[creation implementation](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/6ce678741f6d8f55a6335ae916524e8118b9ed71/internal/servers/tenants_server.go)
explains the Keycloak 26.8 behavior: `trustEmail: false` causes the brokered user's
`email_verified` to be false and the tenant portal's oauth2-proxy refuses the token.
The upstream IdP must emit `email_verified=true` in both the ID token and userinfo
when a userinfo endpoint is configured. Creating a verified company user remains
necessary; it does not by itself prove the downstream broker token is verified.

`trustEmail` does not secure first-login account linking. The same backend comments
explicitly state that linking by email or username does not consult `email_verified`.
Do not describe enabling or disabling this flag as a defense against a tenant IdP
asserting another user's email.

The backend's [organization link implementation](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/6ce678741f6d8f55a6335ae916524e8118b9ed71/internal/keycloak/identity_provider.go)
uses `autoMembership: true`, `membershipType: MANAGED`; GitOps seeded examples use
`UNMANAGED`. These are distinct implementations. Cleanup must retain its existing
organization-member safeguards, because deletion of managed members is destructive.

## Provider APIs and model/subscription utilities

Latest main's [console Application](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/blob/f366884ab50aeee1718fa1d788d1f56446e82bfd/apps/console/application.yaml)
pins console/chart `24820aedc6f03e320a936d854cfa8ef732fc1a11` and backend
`6ce678741f6d8f55a6335ae916524e8118b9ed71`, newer than this project's earlier
`064ebd3699e6fff1613670ba4000ff2a343d5bdc` reference.

The [backend comparison](https://github.com/ai-grid-cloud/ai-grid-provider-backend/compare/064ebd3699e6fff1613670ba4000ff2a343d5bdc...6ce678741f6d8f55a6335ae916524e8118b9ed71)
adds tenant IdP configuration and richer output statuses. Model and subscription
create/delete request contracts remain compatible with the implemented utilities.
Models still use `ListPlacementClusters` and name-based placement; deprecated
`status.placement.locations` is now always empty. Model status separates rollout,
deployment, sync, and MaaS availability. Subscription status is derived from Argo CD
Application health and can now be `Degraded`. Catalog save/absence remains distinct
from live readiness/cleanup; the utilities must preserve that distinction.

`TenantSpec.identityProvider` is optional on create and immutable afterward. The
provider stores only the name of a Secret holding `client-secret`, not its value.
This additive field does not require changing the existing `Tenants/Get` lookup.
Direct Keycloak onboarding does not populate this provider-specific IdP projection;
seeing an organization in the provider console does not establish that its IdP form
can reconstruct externally created configuration.

Internal policy qualification remains correct. Main's
[MaaS subscription and policy examples](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/blob/f366884ab50aeee1718fa1d788d1f56446e82bfd/apps/acm-models/maas/policies/20-tenant-42c3e46f-2477-44d7-a85b-d3b43f6b31fa-maas-policies.yaml)
keep qualified group names in stored owners/subjects. The provider API's existing
bare group input and qualified managed-policy readback should not be changed to
plain policy subjects merely because the token claim changed.

Provider-console authentication remains the OpenShift sign-in path through
kube-auth-proxy, described in the pinned [console README](https://github.com/ai-grid-cloud/ai-grid-cluster-gitops/blob/f366884ab50aeee1718fa1d788d1f56446e82bfd/apps/console/README.md).
It is separate from tenant SSO. The ADR's gateway ID-token/header requirements do
not convert provider utility calls into tenant browser-session requests or require
tenant API keys for provider administration.

## Validation boundaries

This research did not alter a deployment, migrate an existing realm, obtain a user
SSO token, perform inference, or verify a live browser journey. Offline utility
checks support `CPA-GIT-13` and `CPA-UI-11` onboarding prerequisites and identity
isolation coverage; they cannot establish that those product cases passed. Actual
rollout versions and complete broker/gateway/MaaS compatibility must be checked in
the chosen environment before a live acceptance result is reported.

## Read-only environment check

On November 6, `ag create realm qe-identity-contract-preview --cluster ai-grid-hub
--connect-to-grid --dry-run -o json` succeeded against the configured hub and reported
`identity_contract: legacy`. The shared application's effective mappers still use
the earlier organization JSON claim. No realm, organization, IdP, or user was created
or modified. This observation establishes the detected live contract only; it does
not establish the deployed GitOps revision, successful login, restart persistence,
or new-contract acceptance. In particular, merged main is not evidence that this
existing Keycloak database has migrated.
