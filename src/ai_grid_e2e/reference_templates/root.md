---
command: []
summary: Manage AI Grid resources with provider and tenant APIs.
examples:
- ag list models
- ag get organization acme-corp
- ag create realm acme-corp -i
guides:
- command-identities.md
- audit.md
---

Use ag list RESOURCES for collections and ag get RESOURCE NAME_OR_ID for an exact lookup. ai-grid is an executable alias for ag. Execution is automated unless -i or --interactive is supplied. Configuration defaults to .config/ai-grid.yaml; explicit options override configured values. To run ag without uv run and to enable shell tab completion, see the repository README. Keep credentials and private state out of Git.
