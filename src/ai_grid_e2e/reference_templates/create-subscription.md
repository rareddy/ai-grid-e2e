---
command:
- create
- subscription
summary: Give a company's groups access to models, with token limits.
examples:
- '# Prompt for groups and models'
- ag create subscription acme-standard --organization acme-corp -i
- '# Pick groups from the company realm'
- ag create subscription acme-standard --organization acme-corp --groups-from-keycloak -i
- '# Unattended: 1000 tokens per minute on one model'
- ag create subscription acme-standard --organization acme-corp --group research --model opt-125m --token-limit 1000 --window 1m --apply
- '# No token limit'
- ag create subscription acme-open --organization acme-corp --group users --model opt-125m --unlimited --apply
manifest:
  apiVersion: ai-grid.io/v1alpha1
  kind: Subscription
  metadata:
    name: acme-standard
    organization: acme-corp
  spec:
    groups:
    - research
    models:
    - opt-125m
    tokenLimit: 1000
    window: 1m
manifest_options:
- --dry-run
---

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- Shows a preview by default; add `--apply` to make the change (`--dry-run` always previews).
- The provider adds a suffix to NAME (49 characters max) and reports the final ID. Later commands accept either.
- Give `--group` (repeat) names that match the users' groups, `--model` (repeat), and `--token-limit` with `--window`, or `--unlimited`.
- `--groups-from-keycloak` lists the realm's groups to choose from; it needs a Keycloak read token (`AI_GRID_DIRECTORY_READ_TOKEN` or `--token-env`).
