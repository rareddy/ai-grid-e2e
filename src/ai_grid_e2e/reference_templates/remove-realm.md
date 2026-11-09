---
command:
- remove
- realm
summary: Delete a company realm after checking its dependencies.
examples:
- ag remove realm qe-company --dry-run
- ag remove realm qe-company --apply --confirm-realm qe-company
guides:
- create-realm.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Realm
  metadata:
    name: qe-company
manifest_options:
- --dry-run
---

Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Uses Keycloak administration. Requires ownership inventory or explicit --allow-unmanaged and exact realm confirmation. Protects shared realms including saas/main, refuses active organization/IdP dependencies, and preserves organizations and their IdPs. Inspect the full deletion plan before applying.
