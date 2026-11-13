---
command:
- patch
- organization
summary: Patch a provider organization using restricted JSON merge semantics.
examples:
- ag patch organization acme-corp -p '{"spec":{"domains":["acme.corp"]}}'
- ag patch organization acme-corp -p '{"spec":{"identityProvider":{"config":{"clientSecretSecretName":"acme-corp-broker-v2"}}}}'
guides:
- resource-utilities.md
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

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Supports metadata.name (lowercase DNS name), spec.domains and spec.identityProvider. An identityProvider patch merges into the stored IdP: supplied keys must be API IdP fields (Secret references only) and the merged IdP must keep the required OIDC fields and HTTPS endpoints; untouched stored fields are preserved. Added IdPs receive CPA defaults; explicit null resets of title, enabled, defaultScopes and validateSignature restore defaults, and patched strings are trimmed for saved-field verification. Empty IdP patch objects, enabled=false and invalid field types are refused. Removing the IdP is refused, and the preview warns that sign-in changes for every member. Per the contract reference (GitOps main plus PR #294; backend cd03b7f plus PR #86 at 7e848ea, pinned by coordinated GitOps 595a1e2; not yet exercised live), CPA changes it in place, keeping the organization, its UUID and members, and refuses an issuer change after anyone has signed in through it. Does not patch organization identity. Protects seeded/shared organizations. Supply exactly one of --patch/-p or --patch-file. Uses optimistic version locking and saved-field readback, not serving convergence checks. Preview omits values; review the patch file before applying. Both the original and resulting organization names are checked; a rename to a protected or invalid DNS name is refused.
