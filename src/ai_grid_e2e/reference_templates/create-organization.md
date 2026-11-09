---
command:
- create
- organization
summary: Create an organization through the provider Tenants API.
examples:
- ag create organization qe-company --domain company.test --dry-run
- ag create organization qe-company --realm qe-company --keycloak-url https://keycloak.example.test
  --client-secret-name qe-company-broker --domain company.test --dry-run
guides:
- organizations.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Organization
  metadata:
    name: qe-company
  spec:
    realm: qe-company
    domains:
    - company.test
    clientSecretName: qe-company-broker
manifest_options:
- --dry-run
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. NAME must be a lowercase DNS name. An organization can be created without an IdP. For connected onboarding, provide an existing realm/issuer and preconfigured confidential broker client plus a CPA-readable Secret containing client-secret. --idp-config-file accepts CPA IdentityProvider JSON with Secret references, not inline secrets. The provider manages its IdP/organization association. This command does not create the upstream realm, client or Secret. Private UUID ownership receipts are stored in --state-dir.
