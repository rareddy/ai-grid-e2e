---
command:
- create
- realm
summary: Create a company realm in Keycloak.
examples:
- '# Preview'
- ag create realm acme-corp --dry-run
- '# Create with the default groups (admins, users)'
- ag create realm acme-corp --apply
- '# Choose the groups'
- ag create realm acme-corp --group research --group ops --apply
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Realm
  metadata:
    name: acme-corp
manifest_options:
- --dry-run
---

- Runs as the Keycloak admin for the company realm (reference IdP only).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- Creates the realm, its groups, the `saas-broker` client and roles. Groups `admins` and `users` grant the `saas-broker` role of the same name to their members.
- Re-running adds a missing group role mapping to an existing realm.
- Writes the client secret to the hub as Secret `REALM-broker` (change with `--secret-name`) and saves `idp/REALM.json` for `ag create organization --idp-config-file`.
- Next: `ag create organization REALM --domain DOMAIN --idp-config-file idp/REALM.json`. The organization name must equal the realm name.
- Re-running is safe: matching parts are reused, conflicting ones are refused.
