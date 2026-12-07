---
command:
- list
- usage
summary: Show request and token usage, as provider or tenant.
examples:
- '# Last hour, summarised by model'
- ag list usage
- '# Last day, by organization and user'
- ag list usage --since 1d --group-by organization --group-by user
- '# The 20 most recent requests'
- ag list usage --since 1d --limit 20
- '# Your own usage as a tenant user'
- ag list usage --as tenant --session alice-coke --since 1h
- '# Your organization''s usage (organization admins)'
- ag list usage --as tenant --session alice-coke --scope organization --group-by user
---

- Default: provider view, last hour, request and token totals by model.
- `--limit N` lists individual requests instead (up to 1000); `--group-by` changes the summary columns.
- `--since 30m|1h|1d` (max 7 days) or `--start`/`--end` timestamps.
- `--as tenant` uses the user signed in with `ag login`; `--scope organization` needs an organization admin.
- Token totals are what was recorded; they are not a billing report.
