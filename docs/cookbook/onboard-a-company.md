# Onboard a company

Creates company `acme-corp` with email domain `acme.corp`, using Keycloak as the
company's identity provider. Run as the provider admin and Keycloak admin.

## 1. Create the realm

```bash
ag create realm acme-corp --apply
```

This also creates groups `admins` and `users`, the broker client, the hub Secret
`acme-corp-broker`, and the IdP file `.config/idp/acme-corp.json` for the next step.
Extra groups: `ag create group research --realm acme-corp --apply`.

## 2. Create the organization

```bash
ag create organization acme-corp --domain acme.corp \
  --idp-config-file .config/idp/acme-corp.json --apply
ag get organization acme-corp            # note the ID for usage filters
```

The organization name must match the realm name.

## 3. Add users

```bash
export ACME_ALICE_PASSWORD='…'           # or use -i for a masked prompt
ag create user alice --realm acme-corp --email alice@acme.corp \
  --first-name Alice --last-name Morgan \
  --group admins --group users --password-env ACME_ALICE_PASSWORD --apply

ag create user bob --realm acme-corp --email bob@acme.corp \
  --group users --password-env ACME_BOB_PASSWORD --apply
```

Groups decide both the subscriptions a user gets and their role: the `admins` group makes
the user an organization admin, the `users` group an ordinary user.

## Change things later

```bash
ag patch user bob --realm acme-corp -p '{"groups":["users","research"]}' --apply
ag patch user bob --realm acme-corp -p '{"groups":["admins","users"]}' --apply   # make an admin
ag patch user bob --realm acme-corp -p '{"enabled":false}' --apply
ag patch organization acme-corp -p '{"spec":{"domains":["acme.corp","acme.io"]}}' --apply
ag list users --realm acme-corp
```

## Company with its own IdP

Skip steps 1 and 3; point the organization at the existing IdP:

```bash
ag create organization acme-corp --domain acme.corp \
  --realm acme-corp --keycloak-url https://idp.acme.corp \
  --client-secret-name acme-corp-broker --apply
```

The Secret `acme-corp-broker` (key `client-secret`) must already exist in the
`ai-grid-idp-secrets` namespace on the hub.

Commands: [create realm](../cli/ag-create-realm.md) ·
[create organization](../cli/ag-create-organization.md) ·
[create user](../cli/ag-create-user.md) · [patch user](../cli/ag-patch-user.md)
