# Command identities and permissions

AI Grid has two distinct identities for these utilities:

- **Cloud provider admin**: the platform superuser, using cluster-admin/provider access to provision and manage Grid resources.
- **Tenant admin**: a company/domain end user with tenant administration permissions, using company SSO and an isolated tenant session.

A tenant administrator is not a cloud provider administrator. Select the identity
for each operation, not just for the resource name. Backend authorization remains
authoritative; a session alias does not grant a role.

## Customer IdP and Keycloak reference implementation

Production customers bring their own identity provider. Customer users, groups and
directory policies belong to that IdP; Grid organization onboarding connects the
existing identity system through the supported CPA contract.

This framework uses Keycloak as its maintained reference customer IdP. Realm,
user/group and membership/role utilities provision and manage that reference
implementation. They are permanent supported exceptions to the product-API rule,
not temporary substitutes awaiting a Grid user-management API.

A customer does not need a new Keycloak company realm to onboard an external IdP.
Use the supported CPA identity-provider configuration described in
[organization onboarding](organizations.md#create). Keep the customer directory
separate from Grid's shared identity broker and from the Grid organization record.

Organization deletion preserves the company realm and directory users/groups;
directory user/group deletion preserves the CPA organization. Directory membership
does not block organization removal and is not queried through CPA.

Native company user/group provisioning and broker-role assignment use only the
company realm and can precede organization onboarding. They must not depend on
shared `saas` profile settings or IdP/organization lookup. Grid login and entitlement
remain separate platform checks. Historical organization-JSON provisioning retains
its legacy linked-organization checks.

Keycloak provisioning endpoints, subscription group discovery and controlled
password-form automation are specific to the reference implementation. They do
not establish support for arbitrary customer IdP administration or unattended
login. Use supported federation/browser flows and record unsupported capabilities
explicitly. Utilities must preserve the customer's existing directory and accounts.

## API boundary audit

The agreed boundary is the cloud provider admin API or the tenant admin API.
The approved direct Keycloak exceptions are:

| Operation | Keycloak scope |
| --- | --- |
| Realm create/remove and get/list | Company directory lifecycle and inventory; creation prepares its broker client/roles/mappers and reads its client secret for the CPA broker Secret |
| User create/remove and get/list | Users in the selected company realm |
| Group create/remove and get/list | Group definitions in the selected company realm |
| User patch | Enabled state, direct group membership and broker-role assignments |
| Subscription group discovery (`--groups-from-keycloak`, read-only) | Optional group definitions, linked realm/IdP association and broker-claim checks |

Reference-IdP user/group management is explicitly and permanently supported through
Keycloak. These exceptions use separate Keycloak credentials; they do not grant
tenant sessions directory administrator permissions. Organization identity comes
exclusively from CPA. Outside the listed exceptions, unsupported product operations
must be reported as gaps rather than implemented against lower-level systems.

Organization lifecycle/reads, provider resource patches (including `patch organization`),
model deployment/removal, cluster inventory/membership patches use the provider API. Tenant model/subscription reads and API-key management
use tenant APIs. Local login/session, configuration and audit commands are supporting
mechanics. Inference uses the previously requested tenant API-key data plane.
Subscription organization lookup and create/remove use CPA. Only CLI creation with
`--groups-from-keycloak` adds the documented read-only directory lookup. Supplied
groups and manual interactive entry need CPA only. The lifecycle library never
connects to Keycloak; removal also needs CPA only.

Endpoint discovery and authentication also use read-only OpenShift calls for
Routes/HTTPRoutes and context credentials. These support connection setup; they must
not become an alternate implementation of a provider/tenant resource operation.

One approved cluster write accompanies realm lifecycle: the **CPA broker Secret**.
CPA reads an IdP client secret only from a Kubernetes Secret and has no API to
store one, so `ag create realm` writes it on the CPA hub with the hub context's own
login (cloud provider admin), and `ag remove realm` deletes it when this realm
created it and it is unchanged. The write covers only that Secret in the configured
IdP-secret namespace; see [CPA broker Secret](create-realm.md#cpa-broker-secret).

The exception list records the approved scope. Organization and subscription
writes remain CPA operations; user/group exceptions do not authorize direct
Keycloak organization onboarding or unrelated resource operations.

## Commands and intended access

Both cloud provider admins and tenant admins can get/list models and subscriptions.
They read different APIs with different authorization scopes. The table records
that access distinction; implementation status follows it.

| Command | Identity | Scope |
| --- | --- | --- |
| `ag create/remove realm` | Cloud provider admin; Keycloak administrator credential plus the hub context's login for the CPA broker Secret | Company directory and broker-client setup, CPA broker Secret and organization IdP config file; deletion refuses organization/IdP dependencies and cleans only the owned Secret and unchanged file |
| `ag create/remove organization` | Cloud provider admin; provider credential | CPA `Tenants` lifecycle; references the broker Secret written by `ag create realm`; preserves company realms |
| `ag list organizations`, `ag get organization NAME_OR_ID` | Cloud provider admin; provider credential | Platform organizations through the provider `Tenants` API |
| `ag create/remove group` | Cloud provider admin; Keycloak administrator credential | Group definitions in the selected company realm |
| `ag create/remove user` | Cloud provider admin; Keycloak administrator credential | Company users, selected groups and organization role |
| `ag create/remove subscription` | Cloud provider admin; provider credential; separate directory reader only with `--groups-from-keycloak` | CPA organization identity and subscription lifecycle; optional CLI group-discovery exception; library/removal use CPA only |
| `ag deploy/undeploy model` | Cloud provider admin; provider credential | Model deployment and inference-cluster placement; without a preset or image, deploy also reads target ManagedClusters on the hub (read-only GPU capacity check) |
| `ag create/remove api-key` | Tenant admin's domain identity | Eligible subscription selection; creation/revocation restricted to this user's utility-owned keys |
| `ag list api-keys`, `ag get api-key NAME_OR_ID` | Tenant domain identity | Own key metadata; never returns a secret |
| `ag query MODEL_ID` | API-key identity only; no browser, login or SSO | Direct gateway chat inference scoped by the key's subscription, including streaming |
| `ag get/list usage` | Default `--as provider`: cloud provider admin; provider credential. `--as tenant`: signed-in tenant user (browser session) | Provider: recorded request/token summaries or usage-log metadata through the CPA console/Perses relay. Tenant: the same through the portal's Perses proxy, limited by maas-api to the caller's organization (`--scope own` adds the caller); no fallback between the two |
| `ag patch model/subscription/organization/cluster` | Cloud provider admin; provider credential | Supported fields, version lock and readback |
| `ag list/get realms/users/groups`, `ag patch user` | Keycloak administrator or explicitly authorized directory credential | Realm-local inventory, direct groups, broker roles and enabled state |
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
context/token. Only subscription creation with `--groups-from-keycloak` separately
uses a read-only Keycloak credential for group lookup; its organization UUID/name
come from CPA. Realm, group and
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
for patch fields, key inventory and inference limitations.
Ordinary tenant-user capabilities remain subject to backend policy;
being able to see models or create a personal key does not confer provider privileges.
