# Tenant user: keys and inference

Sign in as a company user, create an API key and call a model.

## 1. Sign in

With `tenant.identities.acme-alice` in the [config file](../setup.md#3-write-the-config-file):

```bash
export ACME_ALICE_PASSWORD='…'
ag login --session acme-alice            # headless Chrome fills the login form
```

Or sign in yourself in a browser window (Google, MFA):

```bash
ag login --session acme-alice -i         # answer "browser" at the sign-in method prompt
```

`ag login` is the only command that signs in. The commands below reuse the session by
name; if it has expired they fail with `Session "acme-alice" is not signed in` — run
`ag login` again.

## 2. See what you can use

```bash
ag list models --session acme-alice
ag list subscriptions --session acme-alice     # organization admins
```

## 3. Create a key

```bash
# Pick the subscription from a list
ag create api-key alice-key --session acme-alice \
  --secret-file .secrets/alice.key -i

# Unattended
ag create api-key alice-key --session acme-alice --subscription SUBSCRIPTION_ID \
  --secret-file .secrets/alice.key --expires-in 7d --apply
```

The key is saved once to `.secrets/alice.key` and never printed.

## 4. Call a model

```bash
ag query acme-smollm2 --api-key-file .secrets/alice.key --request-file examples/hello.json
ag query acme-smollm2 --api-key-file .secrets/alice.key --request-file examples/hello.json --stream
```

No login is needed for this, just the key. Write your own request file like
`examples/hello.json` (an OpenAI chat body with `messages`).

## 5. Revoke the key and sign out

```bash
ag remove api-key alice-key --session acme-alice --dry-run   # shows the key ID
ag remove api-key alice-key --session acme-alice --apply --confirm-api-key KEY_ID
ag logout --session acme-alice
```

Test clusters with self-signed certificates: add `--insecure` to every command above,
including `ag login`.

Commands: [login](../cli/ag-login.md) · [create api-key](../cli/ag-create-api-key.md) ·
[query](../cli/ag-query.md) · [remove api-key](../cli/ag-remove-api-key.md)
