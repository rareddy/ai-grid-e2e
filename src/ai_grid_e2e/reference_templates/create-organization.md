---
command:
- create
- organization
summary: Create an organization for a company.
examples:
- '# Onboard a realm made by ag create realm'
- ag create organization acme-corp --domain acme.corp --idp-config-file idp/acme-corp.json --apply
- '# Without an identity provider'
- ag create organization acme-corp --domain acme.corp --apply
- '# With your own IdP settings'
- ag create organization acme-corp --realm acme-corp --keycloak-url https://keycloak.example.test --client-secret-name acme-corp-broker --domain acme.corp --dry-run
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

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- NAME is a lowercase DNS name; give at least one `--domain` (users are matched to the organization by email domain).
- The client secret is referenced by Secret name, never passed in; it must exist in the CPA IdP Secret namespace (default `ai-grid-idp-secrets`) with key `client-secret`.
- A missing Secret can show up as HTTP 404.
