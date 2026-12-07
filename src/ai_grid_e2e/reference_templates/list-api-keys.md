---
command:
- list
- api-keys
summary: List your API keys.
examples:
- ag list api-keys --session acme-alice
---

- Runs as the tenant user signed in with `ag login --session NAME`; it never signs in itself.
- Shows key metadata, never the secrets.
