---
command:
- list
- usage
summary: Fetch provider usage-log request counts, recorded tokens or individual records.
examples:
- ag list usage --since 1h --model smollm2-135m-instruct
- ag list usage --since 1d --limit 20 -o json
- ag list usage --since 1h --organization-id ORGANIZATION_UUID --group-by
  user --group-by model -o json
guides:
- usage.md
- command-identities.md
---

Uses cloud provider admin credentials and the provider API. Provider inventory and tenant inventory can have different visibility. Read-only, browser-free CPA console/Perses API calls. Discovers the configured project and exposed Loki datasource; if several exist, choose --datasource or set provider.usage-datasource in the environment file (the flag wins). No direct Loki access or tenant/provider credential fallback. Defaults to a summary; --summary is optional. Summaries aggregate all matching ingested records in a fixed (start,end] window: request counts by response type and recorded total/prompt/completion tokens from hit records. Missing token samples are null, not zero. Default grouping is model; repeat --group-by for organization, user, subscription or cluster. Filters are exact values. --usage-cluster filters log attribution; --cluster selects the provider hosting cluster. Log records contain selected attributes only, omitting raw bodies and unknown fields. --limit N selects individual logs instead of a summary (1–1000 records); truncated is explicit. --limit cannot be combined with --summary or --group-by. Default lookback is 1h, maximum 7d. --start excludes --since; timestamps require timezone and whole-second precision. Queries reject warnings and unexpected result shapes. Capture/ingestion gaps, fallback zero tokens and producer-cluster labels do not establish billing completeness or inference-spoke attribution. Audit excludes queries/results; resolved replay pins the absolute window. Output may contain user/organization metadata.
