# Create and remove realm groups

Keycloak is the framework’s maintained reference customer IdP. These utilities
manage that reference directory; production customers bring their own IdP. See
[the identity model](command-identities.md#customer-idp-and-keycloak-reference-implementation).

`ag create group` defines an available Keycloak group in a company realm.
`ag create user` offers those definitions dynamically and assigns both directory
membership. Native group membership directly supplies the plain MaaS group claim. Creating a definition
alone does not assign users, organization roles, model access, or subscriptions.

Create the [realm](create-realm.md) and its [organization connection](organizations.md)
before provisioning AI Grid users and grants. Realm creation already creates the
groups `admins` and `users` unless `--group` or `--no-groups` says otherwise
([default directory groups](create-realm.md#default-directory-groups)); use
`ag create group` for any others.

The group utility shares the realm/user commands' environment discovery, administrator
authentication, TLS verification, JSON output, preview/apply flow, and private
[audit log](audit.md). It needs no new MCP servers, skills, or Python dependencies.

```bash
# Preview, then explicitly create. These names are examples, not defaults.
uv run ag create group ai-grid-users --realm acme-corp --cluster ai-grid-hub
uv run ag create group ai-grid-users --realm acme-corp --cluster ai-grid-hub --apply
uv run ag create group ai-grid-admins --realm acme-corp --cluster ai-grid-hub --apply

# Collect the group name and company realm interactively.
uv run ag create group --cluster ai-grid-hub --interactive

# Select available groups during user creation, or use repeatable --group flags.
uv run ag create user bob --realm acme-corp --cluster ai-grid-hub --interactive
uv run ag create user bob --realm acme-corp --cluster ai-grid-hub \
  --email bob@acme.corp --group ai-grid-users --apply
```

Use relative names/paths such as `research` or `engineering/inference`. For nested
groups, create the parent explicitly first. Existing definitions are reused without
changing their attributes or stamping them as newly owned. Repeated creation is a no-op.
No group names are added automatically, and definitions are not inherited from `saas`.

## Groups in the provider console's subscription form

Live read-only verification on November 5, 2026, with console `5f0cdb2` and backend
`064ebd3`, confirmed that the subscription form does not discover Keycloak groups.
Its group control starts empty and offers manual entry: type `ai-grid-users`, then
select **Add group "ai-grid-users"**. Repeat for each intended group. This adds a
subscription owner-group reference; it does not create a Keycloak group or assign users.

Select the company organization and enter the exact emitted plain group name.
The earlier backend qualified subscription and policy groups with an organization UUID;
the updated contract stores the organization ID separately and requires plain groups.
The subscription utility uses the current plain-group contract by default. Optional
`--groups-from-keycloak` discovery detects the linked realm contract for policy verification. Creating an
organization or a group with `ag` does not populate the console's group selector.

This historical browser check reproduced the empty options, observed the manual Add group option,
and recorded only read requests (including Connect `List` POSTs); no subscription was
created. The matching console source initializes choices from an existing subscription
only, and its tenant API has no group-list operation. Automatic group discovery would
require console/backend work. This is a product capability observation, not a passed
subscription-creation acceptance test.

## Removal

```bash
uv run ag remove group ai-grid-users --realm acme-corp --cluster ai-grid-hub

# A terminal asks you to type acme-corp/ai-grid-users.
uv run ag remove group ai-grid-users --realm acme-corp --cluster ai-grid-hub --apply

# Unattended cleanup still requires exact target confirmation.
uv run ag remove group ai-grid-users --realm acme-corp --cluster ai-grid-hub \
  --apply --confirm-group acme-corp/ai-grid-users
```

New definitions carry an `ai-grid-e2e.owner` group attribute. Deletion requires that
utility marker, or explicit `--allow-unmanaged` for a reviewed existing group. Neither
option bypasses confirmation or the empty-group checks. Groups with members or subgroups
cannot be deleted; handle memberships and children separately. `master`, `main`, `saas`,
and the configured shared realm are protected from group operations.

Deletion verifies absence and can be repeated safely. Plans are rechecked on apply,
but concurrent changes should be avoided: Keycloak does not make the safety checks and
deletion one atomic operation. A failed creation may leave a group behind; preview
before retrying. Reused groups are never claimed as utility-owned.

Removing a directory definition does not revoke custom MaaS claims, change subscriptions
or policies, remove brokered accounts, or revoke issued keys. Legacy claims may exist
without native membership, so an empty group is not proof that no MaaS resource refers
to its name. Review those resources separately. See [user access mapping](users.md).

Offline tests validate utility contracts, not live portal login or inference acceptance.
