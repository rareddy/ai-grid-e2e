---
command:
- remove
- realm
summary: Delete a company realm after checking its dependencies.
examples:
- ag remove realm acme-corp --dry-run
- ag remove realm acme-corp --apply --confirm-realm acme-corp
guides:
- create-realm.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Realm
  metadata:
    name: acme-corp
manifest_options:
- --dry-run
---

Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Uses Keycloak administration. Requires ownership inventory or explicit --allow-unmanaged and exact realm confirmation. Protects shared realms including saas/main, refuses active organization/IdP dependencies, and preserves organizations and their IdPs. Inspect the full deletion plan before applying. Typed deletion prompts require --interactive; otherwise provide the exact --confirm-* flag, even with a terminal attached.

After confirmed realm absence, removes its unchanged owned local broker-secret
export and receipt. Use the same --state-dir/AG_STATE_DIR used during creation.
Changed or replaced files are refused, including with --allow-unmanaged. Failed
remote deletion preserves the export; interrupted local cleanup can be retried.
Kubernetes broker Secrets uploaded separately remain administrator-managed.
