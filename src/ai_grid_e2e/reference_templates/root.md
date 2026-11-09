---
command: []
summary: Manage AI Grid resources with provider and tenant APIs.
examples:
- ag list models
- ag get organization qe-company
- ag create realm qe-company -i
guides:
- command-identities.md
- audit.md
---

Use ag list RESOURCES for collections and ag get RESOURCE NAME_OR_ID for an exact lookup. ai-grid is an executable alias for ag. Execution is automated unless -i or --interactive is supplied. Configuration defaults to .config/ai-grid.yaml; explicit options override configured values. Keep credentials and private state out of Git.
