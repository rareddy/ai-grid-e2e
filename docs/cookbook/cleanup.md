# Cleanup

Remove in this order; each step refuses while the next one still depends on it.
Every delete previews first and prints the exact `--confirm-…` value to use.

```bash
# Tenant user: keys, then the session
ag remove api-key alice-key --session acme-alice --apply --confirm-api-key KEY_ID
ag logout --session acme-alice

# Provider admin: subscription, then model
ag remove subscription acme-standard --organization acme-corp \
  --apply --confirm-subscription acme-corp/acme-standard
ag undeploy model acme-smollm2 --apply --confirm-model acme-smollm2

# Users and extra groups
ag remove user alice --realm acme-corp --apply --confirm-user acme-corp/alice
ag remove group research --realm acme-corp --apply --confirm-group acme-corp/research

# Organization, then realm (also removes its hub Secret and IdP file)
ag remove organization acme-corp --apply --confirm-organization ORGANIZATION_ID
ag remove realm acme-corp --apply --confirm-realm acme-corp
```

- Run any of these with `--dry-run` first to see what would go.
- Only resources `ag` created are removed; add `--allow-unmanaged` for others.
  Protected names (`saas`, `main`, the hub, names under `protected:`) are never removed.
- Already gone? Add `--ignore-not-found` to treat that as success.
- `ag logout --all` closes every local session for the environment.
