---
command:
- create
- realm
summary: Create a company directory realm in Keycloak.
examples:
- ag create realm acme-corp -i
- ag create realm acme-corp --dry-run -o json
- ag create realm acme-corp --apply
- ag create realm acme-corp --secret-name acme-broker --apply
- ag create realm acme-corp --group research --group ops --apply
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

Preview is the default. Add --apply to execute; --dry-run forces a preview, including in interactive mode. Interactive execution may offer apply confirmation. Uses Keycloak administration, the approved reference-IdP exception. Discovers Keycloak from configured cluster/context information or accepts --url. Creates the company directory, its directory groups (default admins and users; --group replaces them, --no-groups skips them), prepares its confidential saas-broker client (sign-in callback and the shared broker's post-logout return, KEYCLOAK_URL/realms/SHARED_REALM/broker/REALM/endpoint/logout_response), users/admins roles and native claim mappers, writes the client secret to the CPA hub as the broker Secret, and saves an organization IdP config file. Onboard the organization separately with ag create organization REALM --idp-config-file FILE.

The callback uses the realm name as the company alias, so the organization name must
equal the realm name. The result prints the CPA broker Secret (name, namespace, key
client-secret, hub context) and the organization IdP config file, never the secret. The Secret name is --secret-name, default REALM-broker; it is
written on the CPA hub (provider.context or the only hub cluster) in
provider.idp-secret-namespace (default ai-grid-idp-secrets) with the hub context's
own login, so the environment file is required. Secret bytes go to oc on stdin only.
The Secret is labelled and annotated with its realm; an existing Secret this realm
didn't create, or one holding another value, is refused without changes.
The IdP config file is CPA IdentityProvider JSON (title, saas-broker client ID, Secret
name, issuer and OIDC endpoints, no secret value) at --idp-file, default idp/REALM.json
beside the environment file, mode 0600. An identical file is kept; a private JSON file
with other content is overwritten; a non-private or non-JSON file is refused. The client secret is never saved locally. Existing compatible clients and
Secrets are reused without rotation; conflicting settings are refused. An omitted empty roles-mapper prefix is accepted; a nonempty prefix remains
a conflict.
