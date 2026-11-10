# Engineering request: platform-owned broker profile contract

AI Grid must own the shared broker configuration needed to onboard a customer's
external IdP. A company administrator must not need access to the shared `saas`
realm to create company users or make their supported claims usable in Grid.

## Observed blocker

On 2026-11-09, reference-IdP user creation for `acme-corp/alice` with a company
group and broker `admins` role stopped at the utility's shared-profile check:

```text
Shared identity attributes need admin-only declarations or ADMIN_EDIT policy.
```

A read-only request to `/admin/realms/saas/users/profile` found no
`unmanagedAttributePolicy` and no declarations for `maas_org_id`, `maas_org_name`,
`maas_groups` or `maas_roles`. No shared realm was modified. The observed failure
is a utility preflight rejection; a failed broker login or missing issued-token
claim has **not** been reproduced in this investigation.

## Scope and evidence

This dependency is in the platform broker contract, not a requirement to use
Keycloak as the customer's IdP:

- CPA's organization onboarding creates an OIDC identity provider and installs
  the same broker mappings for it, without testing which product implements the
  upstream IdP. See [`setupIdentityProvider`](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/c5134449f3279abe66caa91797f648afd884a568/internal/servers/tenants_server.go#L766).
- The mapper builder stores the platform-controlled organization ID/name in
  `maas_org_id`/`maas_org_name` and upstream `groups`/`roles` in
  `maas_groups`/`maas_roles`, with `FORCE` sync. See
  [`identityProviderMappers`](https://github.com/ai-grid-cloud/ai-grid-provider-backend/blob/c5134449f3279abe66caa91797f648afd884a568/internal/keycloak/identity_provider.go#L112).
- The shared application reads those user attributes into flat `org_id`,
  `org_name`, `groups` and `roles` claims. See the
  [realm's protocol mappers](https://github.com/rareddy/ai-grid-cluster-gitops/blob/50874aa668b38ddd2c0e306494d0b8d8c0f5e305/apps/keycloak/base/manifests/realms/saas-realm.json#L35).
- The reviewed realm import includes `ADMIN_EDIT` in the user-profile provider
  component. See the [profile component](https://github.com/rareddy/ai-grid-cluster-gitops/blob/50874aa668b38ddd2c0e306494d0b8d8c0f5e305/apps/keycloak/base/manifests/realms/saas-realm.json#L222).
- Existing-realm reconciliation does not apply that component: its
  [settings update](https://github.com/rareddy/ai-grid-cluster-gitops/blob/50874aa668b38ddd2c0e306494d0b8d8c0f5e305/apps/keycloak/base/manifests/scripts/sync-saas-realm.py#L171)
  accepts scalar top-level settings, its partial-import list excludes components,
  and the [sync sequence](https://github.com/rareddy/ai-grid-cluster-gitops/blob/50874aa668b38ddd2c0e306494d0b8d8c0f5e305/apps/keycloak/base/manifests/scripts/sync-saas-realm.py#L335)
  contains no user-profile update.

Sources were reviewed locally at the cited revisions. The backend revision matches
the deployed-source archive used for this investigation. The GitOps revision is
the local checkout, not a claim that current upstream `main` was fetched or that
its profile component was successfully applied to this environment.

Any external OIDC IdP onboarded through this mapper path shares the platform-side
attribute dependency. This does not establish runtime failure for every external
IdP, support for other protocols, or an equivalent contract for direct LDAP
federation. Whether Keycloak's built-in broker mappers require these profile
declarations for persistence, and whether the utility's guard is stricter than
the real runtime, still needs engineering validation.

There is a concrete reason to question the utility guard. The live deployment
image is `quay.io/keycloak/keycloak:26.8.0` (read from its Deployment). In that
version, the [OIDC broker attribute mapper](https://github.com/keycloak/keycloak/blob/26.8.0/services/src/main/java/org/keycloak/broker/oidc/mappers/UserAttributeMapper.java#L171)
updates `UserModel` attributes directly, as does the
[hardcoded mapper](https://github.com/keycloak/keycloak/blob/26.8.0/services/src/main/java/org/keycloak/broker/provider/HardcodedAttributeMapper.java#L102).
The [first-login user creation](https://github.com/keycloak/keycloak/blob/26.8.0/services/src/main/java/org/keycloak/authentication/authenticators/broker/IdpCreateUserIfUniqueAuthenticator.java#L99)
also copies broker attributes into the user model, and the
[token attribute mapper](https://github.com/keycloak/keycloak/blob/26.8.0/services/src/main/java/org/keycloak/protocol/oidc/mappers/UserAttributeMapper.java#L96)
reads model attributes for claims. These paths do not demonstrate a requirement
for admin REST profile writes. Other login-flow/profile processing still needs
validation; missing `ADMIN_EDIT` alone is not evidence of a product login defect.

## Requested change and acceptance

The native company provisioning utility now avoids shared-profile and linked-IdP
checks entirely. User creation, membership/role assignment and group selection
operate on the external company realm, including before Grid onboarding. This
resolves the reported local provisioning blocker without changing `saas`. The
platform contract investigation below remains separate from that fix; historical
organization-JSON provisioning still performs legacy connection checks.

1. Confirm and document the supported shared-profile contract. Reproduce first
   and repeated broker logins with the observed undeclared-attribute profile;
   inspect stored attributes and issued claims. Specifically determine whether
   Keycloak's built-in IdP mappers bypass user-profile validation. If undeclared
   attributes persist and produce the correct claims securely, revise or remove
   the overly strict utility preflight against that verified contract rather
   than requiring an unnecessary platform change. Otherwise, confirm the product
   gap before selecting a migration.
2. If declarations/policy are required, make platform installation and upgrade
   reconcile them idempotently. Prefer narrowly declared administrator-controlled
   fields, or explicitly approve `ADMIN_EDIT`. Preserve unrelated profile fields,
   users, organization/IdP links and existing credentials; do not reset `saas`.
3. Validate fresh installation and upgrade from an existing realm with this
   missing configuration. Repeated reconciliation must preserve IDs and data.
4. Onboard the reference Keycloak IdP and a supported external OIDC IdP through
   CPA. Company administrators must need no shared-realm access. Verify trusted
   organization identity and selected groups/roles on initial and subsequent
   login, including group/role changes and cross-organization isolation.
5. Prove end users cannot change organization bindings or authorization grants
   through self-service profile updates or asserted foreign organization claims.
6. Surface an actionable platform readiness error through the supported provider
   workflow if its shared authorization contract is missing. Customer-directory
   utilities must neither change `saas` nor present such repair as a company task.

Until the contract is established, report Grid broker-login acceptance as unverified;
do not block native company provisioning on it. Do not count either the earlier
utility preflight or successful local provisioning as evidence that external-IdP
login has failed or passed.
