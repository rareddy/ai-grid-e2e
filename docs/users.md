# Create and remove users

Keycloak is the framework’s maintained reference customer IdP. These utilities
manage that reference directory; production customers bring their own IdP. See
[the identity model](command-identities.md#customer-idp-and-keycloak-reference-implementation).

`ag create user` provisions a realm-local account, joins selected company groups and
assigns the company's `saas-broker` client roles. It shares environment discovery, administrator
authentication, TLS, preview/apply, JSON output and private [audit logs](audit.md).

The current flow follows the [Keycloak Admin UI guide](../../ai-grid-work-notes/reference/keycloak-company-realm-admin-ui.md).
Company group memberships directly supply `groups`; native `saas-broker` client roles
supply `roles`. The shared broker supplies the trusted organization UUID and name.
No company `maas_groups` or `maas_roles` attributes are written.

## Shared realm prerequisite

Company user/group provisioning is independent of the platform broker. With the
current native claim mappings, user creation and group selection read and write
only the company realm. They do not inspect `saas` profiles, organizations, IdPs or
token mappers. They can run before a Grid organization exists.

Platform engineering owns the shared `saas` realm and customer IdP onboarding.
Company administrators should not modify it. Successful local provisioning does
not establish that Grid login or authorization works; verify those separately
after [CPA organization onboarding](organizations.md). The earlier `ADMIN_EDIT`
preflight was a utility coupling, not proof of a product login failure. See the
[platform contract investigation](shared-idp-profile-gap.md).

## Create a user

Create the [realm](create-realm.md), then its users. Realm creation creates the groups
`admins` and `users` by default, and the interactive group choice lists them; add
other groups with `ag create group`. Onboard the [organization](organizations.md)
separately before Grid login:

```bash
uv run ag create group ai-grid-users --realm acme-corp --cluster ai-grid-hub --apply
uv run ag create group ai-grid-admins --realm acme-corp --cluster ai-grid-hub --apply
uv run ag create user --realm acme-corp --cluster ai-grid-hub --interactive
```

`--realm` takes the realm NAME shown by `ag list realms` (for example `acme-corp`),
not an email domain. User and group commands check the realm first; a missing one
fails with `Keycloak realm 'acme.corp' was not found.` and names similar realms.

The picker reads available company groups dynamically, displays a plain list, and asks
yes/no for each. It has no numbered options, pages or built-in group names. Use repeatable
`--group NAME` flags to select groups without prompts. Inputs supplied as flags are not
prompted again. A new password is collected twice with masked input (one `*` per character) during apply.

```bash
# Preview Bob’s account.
uv run ag create user bob --realm acme-corp --cluster ai-grid-hub \
  --email bob@acme.corp --group ai-grid-users

# Apply; a terminal prompts for the initial password.
uv run ag create user bob --realm acme-corp --cluster ai-grid-hub \
  --email bob@acme.corp --group ai-grid-users --apply

# Explicitly assign an organization administrator role.
uv run ag create user alice --realm acme-corp --cluster ai-grid-hub \
  --email alice@acme.corp --group ai-grid-admins --role admins --apply
```

For Jenkins, bind the initial password to `AI_GRID_USER_PASSWORD` or select another
variable with `--password-env`. New user passwords are always permanent
(`temporary: false`). `--permanent-password` remains a compatibility flag;
it is not required. Resource files may omit `permanentPassword` or set it to `true`;
`false` is rejected.
Existing passwords are always preserved.

Supplied email addresses are marked verified by default for this reference-IdP
provisioning utility, including `alice@acme.corp`. Repeating `ag create user` also
marks an existing email verified and removes only its `VERIFY_EMAIL` required
action. Passwords, memberships, roles and unrelated required actions are preserved.
The old `--verify-test-email` flag and `verifyTestEmail` resource property remain
accepted for compatibility; neither is required, and no `.test` suffix is needed.
An account with no email is not marked verified. No verification message is sent.

This changes only the company account. If the platform's IdP configuration does not
trust upstream email verification, shared-realm verification is a separate platform
login concern; the user utility does not update `saas` or its trust settings.

Omit both `--group` and `--role` in a flag-only command for a local account without
AI Grid grants. In interactive mode, `--no-groups` skips the group picker. Administration
realms and privileged/service usernames remain protected.

## Groups, roles and organization binding

Group choices come from definitions, including groups with no members. Native mapping
emits leaf names without paths. Top-level groups are simplest; nested groups work only
when their leaf names are unique within the company. Duplicate emitted names stop
selection instead of guessing. Use the displayed leaf name with `--group` on the native
contract. Group creation still takes its directory path when creating a nested group.

Selected groups must exist. Existing memberships are preserved. Organization role
defaults to the `saas-broker` client role `users` when groups are supplied;
`--role admins` explicitly assigns organization administration. Group names containing
`admin` do not grant it. The client roles must already exist and be included in broker
role scope mappings when **Full Scope Allowed** is disabled.

| Selection | Token groups | Broker client role |
| --- | --- | --- |
| `--group research` | `research` | `users` |
| `--group ai-grid-admins` | `ai-grid-admins` | `users` |
| `--group ai-grid-admins --role admins` | `ai-grid-admins` | `admins` |

These client roles do not grant Keycloak directory administration. The optional
`realm-management` delegation in the guide must be assigned separately by an administrator.

For native grants, the tool validates only the company broker's outgoing group/role
mappers, role definitions and scope. It does not look up an organization or assert
Grid access. Results include the expected groups/roles, without an inferred
organization UUID or shared IdP alias. This does not require a portal client named
`tenant-demo`.

The shared account receives `maas_groups`, `maas_roles`, `maas_org_id` and `maas_org_name`
at the next broker login. On the updated contract, subscriptions/policies use the exact
plain group names plus a separate organization ID. No subscription, API key, brokered
account or live login is created by user provisioning.

Complete legacy organization-JSON connections retain their previous attribute transport
and shared connection checks. Only that historical path uses `--organization-alias`
to select the organization and `--shared-realm` to select the broker realm. Native
provisioning accepts `--organization-alias` for compatibility, warns and ignores it;
omit it in new commands. `--shared-realm` still protects that realm from mutations.
Existing flat company attribute mappers or stale company authorization attributes require
explicit migration; the utility does not silently convert them or recreate accounts.
Preview/results report the detected `identity_contract` and expected groups/roles;
they do not prove a token or browser login succeeded.

## Existing users and ownership

Compatible users are reused in place. Grant assignment is additive: it preserves user
IDs, passwords, other attributes, existing roles and memberships. Leaving a group
unselected does not revoke a grant. Identity conflicts, disabled/external accounts,
missing role definitions and incompatible mappers stop before writes.

New users receive an administrator-only `ag_user_owner` attribute for safe removal.
The utility declares only this ownership field in the company user profile, preserving
other profile settings. Reused accounts are not marked as newly owned. The schema field
remains after account deletion. Partial failure retains ownership for a retry and never
resets an existing password.

## Removal

```bash
# Preview.
uv run ag remove user bob --realm acme-corp --cluster ai-grid-hub

# With -i, type acme-corp/bob when asked.
uv run ag remove user bob --realm acme-corp --cluster ai-grid-hub --apply -i

# Explicit confirmation for an unattended job.
uv run ag remove user bob --realm acme-corp --cluster ai-grid-hub \
  --apply --confirm-user acme-corp/bob
```

Unmarked existing accounts additionally require `--allow-unmanaged`, which selects
that one user for deletion without claiming prior ownership. All other user safeguards
and exact target confirmation still apply. A missing user is an error (exit 1) unless
`--ignore-not-found` is given. The command verifies
absence after deletion; repeating a successful cleanup does not delete other accounts.
Confirmation is audited and omitted from replay commands to require fresh authorization.

Deletion removes the selected account's credentials, local memberships/links, and sessions
in that realm. It preserves the realm, organization, shared mappers, and other users.
A brokered `saas` account created by a later login is a separate identity and is not
automatically deleted or unlinked by removing the upstream company account. Review and
remove that shared account separately when appropriate. API keys, subscriptions, and
other application grants require their own lifecycle cleanup. User deletion is not
proof that existing tokens or issued API keys have been revoked.

This command does not perform browser login, auto-link matching shared accounts, issue
API keys, or prove inference access. New users may need first-login profile completion
and shared-realm email verification. Perform a fresh broker/portal login and inspect
the final claims and subscription access before reporting a customer journey passed.

### Shared broker behavior at first sign-in

With the coordinated identity change (`ai-grid-cluster-gitops` PR #294 with
`ai-grid-provider-backend` PR #86), the platform-owned `saas` broker treats the
company user as follows. These are platform settings; this command doesn't change them.

- **Local username:** the broker gives each newly imported user a generated
  username (`${UUID}`, set once at import). The company username is copied into
  `maas_preferred_username` and emitted as the optional `preferred_username` claim.
  The broker's `iss` and `sub` identify the platform user, so look up the brokered
  account through its identity-provider link, not by company username or email.
- **Profile:** the `saas` user profile requires email, first name and last name.
  Create users meant for automated browser login with `--email`, `--first-name`
  and `--last-name`. Otherwise the first sign-in shows Keycloak's review-profile
  form, which the automated login adapter doesn't complete.
- **Existing accounts:** the first broker login flow requires a unique local account.
  Sign-in stops if a `saas` account already matches the user's email or username,
  for example one left from an earlier run. Remove or link that account before
  retrying.

Offline utility tests support prerequisites for planned `CPA-GIT-13` / `RHAI-19925`
(`P0`, `Partial`, cloud provider admin); they are not execution results for that case.
