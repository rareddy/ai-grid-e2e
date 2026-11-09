# Command identities and permissions

AI Grid has two distinct identities for these utilities:

- **Cloud provider admin**: the platform superuser, using cluster-admin/provider access to provision and manage Grid resources.
- **Tenant admin**: a company/domain end user with tenant administration permissions, using company SSO and an isolated tenant session.

A tenant administrator is not a cloud provider administrator. Select the identity
for each operation, not just for the resource name. Backend authorization remains
authoritative; a session alias does not grant a role.

## API boundary audit

The agreed boundary is the cloud provider admin API or the tenant admin API.
Realm utilities and read-only subscription group discovery are the approved direct
Keycloak exceptions. Subscription group discovery includes the linked realm/IdP
association and broker-claim checks needed to validate the choices; organization
identity comes exclusively from CPA. Unsupported product
operations must be reported as gaps rather than implemented against lower-level
systems. The command table below describes current implementation, including
these deviations identified on 2026-11-08; it does not authorize them:

| Existing command | Deviation |
| --- | --- |
| `create/remove user`, `list/get users`, `patch user` | Direct Keycloak user, group-membership and broker-role APIs |
| `create/remove group`, `list/get groups` | Direct Keycloak directory APIs |

Organization lifecycle/reads, provider resource patches (including `patch organization`),
model deployment/removal, cluster inventory/membership patches and provider member
listing use the provider API. Tenant model/subscription reads and API-key management
use tenant APIs. Local login/session, configuration and audit commands are supporting
mechanics. Inference uses the previously requested tenant API-key data plane.
Subscription organization lookup and create/remove use CPA. Creation retains the
documented read-only Keycloak group lookup; removal never connects to Keycloak.

Endpoint discovery and authentication also use read-only OpenShift calls for
Routes/HTTPRoutes and context credentials. These support connection setup; they must
not become an alternate implementation of a provider/tenant resource operation.

This audit records policy and existing behavior. The deviations above still exist
in the code and require migration to supported product APIs or removal from the CLI.

## Commands and intended access

Both cloud provider admins and tenant admins can get/list models and subscriptions.
They read different APIs with different authorization scopes. The table records
that access distinction; implementation status follows it.

| Command | Identity | Scope |
| --- | --- | --- |
| `ag create/remove realm` | Cloud provider admin; Keycloak administrator credential | Company realm only; deletion refuses organization/IdP dependencies |
| `ag create/remove organization` | Cloud provider admin; provider credential | CPA `Tenants` lifecycle; OIDC client/Secret preparation is external; preserves company realms |
| `ag list organizations`, `ag get organization NAME_OR_ID` | Cloud provider admin; provider credential | Platform organizations through the provider `Tenants` API |
| `ag create/remove group` | Cloud provider admin; Keycloak administrator credential | Group definitions in the selected company realm |
| `ag create/remove user` | Cloud provider admin; Keycloak administrator credential | Company users, selected groups and organization role |
| `ag create/remove subscription` | Cloud provider admin; provider credential; separate read-only Keycloak group credential for creation | CPA organization identity and subscription lifecycle; documented group-discovery exception; removal needs CPA only |
| `ag deploy/undeploy model` | Cloud provider admin; provider credential | Model deployment and inference-cluster placement |
| `ag create/remove api-key` | Tenant admin's domain identity | Eligible subscription selection; creation/revocation restricted to this user's utility-owned keys |
| `ag list api-keys`, `ag get api-key NAME_OR_ID` | Tenant domain identity | Own key metadata; never returns a secret |
| `ag query MODEL_ID` | API-key identity only; no browser, login or SSO | Direct gateway chat inference scoped by the key's subscription, including streaming |
| `ag get/list usage` | Cloud provider admin; provider credential | Recorded request/token summaries or selected usage-log metadata through the CPA console/Perses relay; no tenant metrics fallback |
| `ag patch model/subscription/organization/cluster` | Cloud provider admin; provider credential | Supported fields, version lock and readback |
| `ag list/get realms/users/groups`, `ag patch user` | Keycloak administrator or explicitly authorized directory credential | Realm-local inventory, direct groups, broker roles and enabled state |
| `ag list organization-members ORGANIZATION` | Cloud provider admin; provider credential | Organization's brokered directory members |
| `ag list clusters`, `ag get cluster ID` | Cloud provider admin; provider credential | ManagedCluster catalog; Grid membership changes use `patch cluster` |
| `ag get/list models`, `ag get model ID` — provider access | Cloud provider admin; provider credential | Platform model catalog through the provider API |
| `ag get/list models`, `ag get model ID` — tenant access | Tenant admin or authorized tenant user | Tenant model API; only models visible to the signed-in user |
| `ag get/list subscriptions`, `ag get subscription NAME` — provider access | Cloud provider admin; provider credential | Platform subscription catalog through the provider API |
| `ag get/list subscriptions`, `ag get subscription NAME` — tenant access | Tenant admin's domain identity | Tenant subscription API; only subscriptions administered by that user; read-only |
| `ag login` | Tenant domain identity | Open or reuse the selected user's verified browser session |
| `ag get/list sessions`, `ag logout` | Local session management | Inspect/close this environment's local browser sessions; no provider privilege required |

`get` and `list` are aliases in the current CLI. Model lifecycle verbs are `deploy`
and `undeploy`; there is no `create model` or `remove model` command.
Realm, group and user operations currently use provisioning credentials; tenant-side
delegation for those operations is not implemented. Currently, model/subscription
`get/list` commands default to the tenant path. Use `--as provider` to select the
provider API and platform credentials, or `--as tenant` explicitly for tenant reads.
The selector chooses an authentication/API path; it does not impersonate a user or
grant privileges. Incompatible options from the other path are rejected.
See [shared configuration](cli/configuration.md) for connection setup and
[provider inventory](provider-inventory.md) for examples.

## Credentials

Provider operations, including organization lifecycle, use the configured OpenShift
context/token. Subscription creation separately uses a read-only Keycloak credential
for group lookup; its organization UUID/name come from CPA. Realm, group and
user operations use a Keycloak administrator credential; cluster access can discover
the deployment and obtain configured bootstrap credentials. These are different
authentication mechanisms within the cloud administrator's provisioning workflow.

Tenant operations use the selected `tenant.identities` entry and `--session`, or an
explicit end-user SSO token. Cluster-admin may discover the public tenant endpoint,
but its credential is never used for the tenant request. A tenant command never
falls back to provider credentials.

## Subscriptions and API keys

The cloud provider admin creates a subscription for an organization and its groups,
with models and token limits. The tenant admin selects one eligible subscription
when creating an API key (`--subscription NAME`). Each key is bound to that one
subscription and its current entitlements; multiple keys can select the same
subscription. Creating or revoking a key does not create or remove its subscription.

The tenant-admin subscription listing and the key-creation selector serve different
purposes: administered inventory does not by itself establish eligibility to create
a personal key. The backend supplies the eligible subscriptions for that user.

Inference queries use `ag query MODEL_ID` and the issued API key with its
subscription's model access and limits. See [resource utilities](resource-utilities.md)
for patch fields, key inventory, inference and member API limitations.
Ordinary tenant-user capabilities remain subject to backend policy;
being able to see models or create a personal key does not confer provider privileges.
