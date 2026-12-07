---
command:
- patch
- organization
summary: Change an organization's name, domains or identity provider.
examples:
- '# Change the domains'
- ag patch organization acme-corp -p '{"spec":{"domains":["acme.corp"]}}'
- '# Point the IdP at a new Secret'
- ag patch organization acme-corp -p '{"spec":{"identityProvider":{"config":{"clientSecretSecretName":"acme-corp-broker-v2"}}}}'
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
- --patch
- '{"spec":{"domains":["acme.corp"]}}'
---

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- JSON merge patch: objects merge, arrays replace, `null` deletes. Give `-p` or `--patch-file`, not both.
- Fails on a concurrent change (version lock) and verifies the saved fields; it does not wait for serving.
- Patchable: `metadata.name`, `spec.domains`, `spec.identityProvider` (merged into the stored IdP; Secret references only).
- Removing or disabling the IdP is refused; the issuer cannot change once someone has signed in.
