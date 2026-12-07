---
command: []
summary: Manage an AI Grid from the command line.
examples:
- '# What models can I use?'
- ag list models
- '# Look up one organization'
- ag get organization acme-corp
- '# Create a company realm, answering prompts'
- ag create realm acme-corp -i
---

- `ag VERB RESOURCE [NAME]`, like kubectl. `ai-grid` is an alias for `ag`.
- Settings come from `.config/ai-grid.yaml`; flags override them. See [configuration](configuration.md).
- Commands never prompt unless you pass `-i`.
- Changes preview first; add `--apply` to make them.
