# Usage

Request and token counts from the usage logs.

## As the provider admin

```bash
ag get usage                                       # last hour, by model
ag get usage --since 1d --group-by organization --group-by user
ag get usage --since 1d --organization-id ORGANIZATION_ID --model acme-smollm2
ag get usage --since 15m --limit 20                # individual requests
ag get usage --start 2026-12-01T00:00:00Z --end 2026-12-02T00:00:00Z -o json
```

## As a tenant user

```bash
ag get usage --as tenant --session acme-alice                        # your own
ag get usage --as tenant --session acme-alice --scope organization --group-by user   # admins
```

Logs can lag a few minutes behind requests. Token counts are what the gateway
recorded, not a bill.

Command: [get usage](../cli/ag-get-usage.md)
