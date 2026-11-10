---
command:
- create
- realm
summary: Create a company directory realm in Keycloak.
examples:
- ag create realm acme-corp -i
- ag create realm acme-corp --dry-run -o json
- ag create realm acme-corp --secret-file .secrets/acme-corp-broker.secret --apply
guides:
- create-realm.md
- organizations.md
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Realm
  metadata:
    name: acme-corp
manifest_options:
- --dry-run
---

Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Uses Keycloak administration, the approved reference-IdP exception. Discovers Keycloak from configured cluster/context information or accepts --url. Creates the company directory, prepares its confidential saas-broker client, users/admins roles and native claim mappers, then saves the client secret to a private local file. Onboard the organization separately with ag create organization.

The callback uses the realm name as the company alias. The result prints secret_file,
never its contents. --secret-file selects the initial output path; otherwise a
target-scoped path under AG_SECRETS_DIR/realms (default .secrets/realms) is used.
Exact bytes have no trailing newline, so use the file with oc create secret
--from-file=client-secret=PATH as an external setup step in CPA's configured IdP
Secret namespace. File mode is 0600; parent directories must be private (0700).
Receipts under AG_STATE_DIR/realms (default .state/realms), or --state-dir, track
cleanup. Existing compatible clients and exports are reused without rotation;
conflicting settings or untracked files are refused. An omitted empty roles-mapper
prefix is accepted; a nonempty prefix remains a conflict. No Kubernetes Secret is
created automatically. See the realm guide for the copyable setup sequence.
