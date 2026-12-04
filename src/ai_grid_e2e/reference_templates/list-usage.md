---
command:
- list
- usage
summary: Fetch usage-log request counts, recorded tokens or individual records, as provider or tenant.
examples:
- ag list usage --since 1h --model smollm2-135m-instruct
- ag list usage --since 1d --limit 20 -o json
- ag list usage --since 1h --organization-id ORGANIZATION_UUID --group-by
  user --group-by model -o json
- ag list usage --as tenant --session alice-coke --since 1h
- ag list usage --as tenant --session alice-coke --scope organization --group-by user
guides:
- usage.md
- command-identities.md
---

Default --as provider uses cloud provider admin credentials and the provider API: read-only, browser-free CPA console/Perses API calls. --as tenant uses the signed-in tenant user's browser session instead (described below). Provider and tenant visibility differ. Discovers the configured project and exposed Loki datasource; if several exist, choose --datasource or set provider.usage-datasource in the environment file (the flag wins). No direct Loki access or tenant/provider credential fallback. Defaults to a summary; --summary is optional. Summaries aggregate all matching ingested records in a fixed (start,end] window: request counts by response type and recorded total/prompt/completion tokens from hit records. Missing token samples are null, not zero. Default grouping is model; repeat --group-by for organization, user, subscription or cluster. Filters are exact values. --usage-cluster filters log attribution; --cluster selects the provider hosting cluster. Log records contain selected attributes only, omitting raw bodies and unknown fields. --limit N selects individual logs instead of a summary (1–1000 records); truncated is explicit. --limit cannot be combined with --summary or --group-by. Default lookback is 1h, maximum 7d. --start excludes --since; timestamps require timezone and whole-second precision. Queries reject warnings and unexpected result shapes. Capture/ingestion gaps, fallback zero tokens and producer-cluster labels do not establish billing completeness or inference-spoke attribution. Audit excludes queries/results; resolved replay pins the absolute window. Output may contain user/organization metadata. With --as tenant, reads as the signed-in tenant user through the portal's Perses proxy (the same session as other tenant commands; no provider credentials). The datasource is the one the portal's usage dashboard uses for this user: --scope own (default) is the user's own usage; --scope organization is the whole organization and needs an organization admin. maas-api restricts every tenant query to the caller's organization, so organization filters cannot widen it. --datasource is provider-only and --scope is tenant-only. Text output is a table of the rows (window on stderr); -o json/yaml returns one report object with the window, filters and rows; -o name is refused.
