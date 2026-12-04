# List subscriptions as a tenant admin

This is the default `--as tenant` path. Cloud provider admins use a separate
[provider inventory API](provider-inventory.md) through `--as provider`.

List the subscriptions administered by the selected domain user:

```bash
uv run --extra ui ag get subscriptions --session acme-alice
uv run --extra ui ag get subscription acme-standard --session acme-alice
uv run --extra ui ag list subscriptions --session acme-alice --output json
```

See [shared configuration](cli/configuration.md) for environment YAML, connection
options, credential references, TLS and interactive defaults.

The identity must have the relevant tenant organization administrator role.

Text output shows subscription names, organization IDs, owner groups, models and
returned token limits/windows. `unlimited` is shown only when explicitly returned;
missing limits are labelled `not returned`. There is no paging. The optional name
matches the exact subscription identifier, not its display name. An empty inventory
prints `No resources found.` on stderr and exits 0; authentication failures, unavailable endpoints and malformed responses
are errors. Duplicate backend rows are preserved.

This is the tenant administrator's inventory, which includes subscriptions they
administer even when they are not an owner. A subscription they only own is excluded.
Visibility is based on the authenticated user's backend authorization. No provider
console credentials, Kubernetes reads or identity-header overrides are used.

Browser sessions call the portal's `/maas-portal/maas/api/v1/admin-subscriptions`
endpoint. Direct `--user-token-env` mode reads `/maas-api/v1/subscriptions` and retains
only rows carrying the server's `admin` role. No fallback to the portal's platform
`/all-subscriptions` list is attempted. API-key creation continues to use its personal
subscription selector through `/subscriptions`.

JSON output preserves the selected endpoint's unwrapped array (the single object for
an exact name). Portal admin items use
`name`, `modelRefs[].tokenRateLimits` and `tokenMetadata.organizationId`; direct-token
items use `subscription_id_header`, `model_refs[].token_rate_limits` and
`organization_id`. Other returned fields are retained. This inventory does not prove
subscription readiness, effective quota enforcement or inference availability.

Private audit events record the verified subject, endpoint, result count and resolved
replay command. Subscription response bodies and credentials are excluded.

Offline checks support TA-01 / RHAI-17179 (P0, Partial, U-TA-A) and T-UI-03 /
RHAI-17180 (P0, Auto, U-T-A1) prerequisites. They do not execute those acceptance
cases or establish live organization isolation. The reviewed portal contract is
[dashboard 806ff64d](https://github.com/opendatahub-io/odh-dashboard/blob/806ff64d711b15b3f8066464bb3e05f82aca7050/packages/maas/bff/internal/api/subscription_handlers.go).
