---
command:
- list
- clusters
summary: List Grid clusters.
examples:
- ag list clusters
- '# Only clusters that can serve models'
- ag list clusters --type inference
- ag list clusters --type ingress -o json
---

- Runs as the cloud provider admin (`provider.*` settings or `--provider-*` options).
- `--type ingress` / `inference` include `combined` clusters; `--type combined` shows only those.
