---
command:
- create
- realm
summary: Create a company directory realm in Keycloak.
examples:
- ag create realm qe-company -i
- ag create realm qe-company --dry-run -o json
guides:
- create-realm.md
- organizations.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Realm
  metadata:
    name: qe-company
manifest_options:
- --dry-run
---

Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Uses Keycloak administration, the approved realm exception. Discovers Keycloak from configured cluster/context information or accepts --url. This creates the directory only; onboard the organization separately with ag create organization.
