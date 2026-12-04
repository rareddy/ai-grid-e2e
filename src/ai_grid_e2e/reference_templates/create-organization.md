---
command:
- create
- organization
summary: Create an organization through the provider Tenants API.
examples:
- ag create organization acme-corp --domain acme.corp --dry-run
- ag create organization acme-corp --realm acme-corp --keycloak-url https://keycloak.example.test
  --client-secret-name acme-corp-broker --domain acme.corp --dry-run
guides:
- organizations.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Organization
  metadata:
    name: acme-corp
  spec:
    realm: acme-corp
    domains:
    - acme.corp
    clientSecretName: acme-corp-broker
manifest_options:
- --dry-run
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. NAME must be a lowercase DNS name. At least one domain is required (repeat --domain): CPA finds a user's organization, and its identity provider, by email domain. With -i and no --domain, a prompt collects comma-separated domains. An organization can be created without an IdP. For connected onboarding, provide an existing realm/issuer and preconfigured confidential broker client plus a CPA-readable Secret containing client-secret. --idp-config-file accepts CPA IdentityProvider JSON with Secret references, not inline secrets. The Secret reference (--client-secret-name or clientSecretSecretName) is a plain Kubernetes Secret name such as REALM-broker, without a namespace; invalid names are refused before CPA is called. The provider manages its IdP/organization association. This command does not create the upstream realm, client or Secret; for a reference realm, ag create realm writes the broker Secret and an IdP config file for --idp-config-file. Private UUID ownership receipts are stored in --state-dir.

The broker Secret must exist in the namespace selected by CPA's
AI_GRID_IDP_SECRET_NAMESPACE setting, with key client-secret. The current
development deployment uses ai-grid-idp-secrets. A missing referenced Secret can
produce HTTP 404 from Tenants/Create. Inspect organization inventory and verify
these prerequisites before retrying; failed creation may leave partial state.
