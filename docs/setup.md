# Set up ag

## 1. Install

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and `oc`. From the repository root:

```bash
uv tool install --editable '.[ui]'    # puts ag on your PATH (~/.local/bin)
ag --help
```

The `ui` extra is only for `ag login` (it drives Google Chrome). Without installing,
prefix commands with `uv run` (`uv run --extra ui` for `ag login`).

Tab completion (bash; add to `~/.bashrc`):

```bash
eval "$(uvx --from argcomplete register-python-argcomplete ag ai-grid)"
```

## 2. Log in to the clusters

`ag` only uses the kube contexts listed in its config file and never logs in to a
cluster itself. Log in with `oc login` as usual, then check each context you will list:

```bash
oc --context ai-grid-hub whoami
```

## 3. Write the config file

```bash
mkdir -p .config && cp examples/environment.example.yaml .config/ai-grid.yaml
```

The minimum to edit:

```yaml
clusters:                      # kube contexts ag may use
- name: ai-grid-hub
  cluster: {role: hub, kube-context: ai-grid-hub}
contexts:
- name: local
  context:
    clusters: [ai-grid-hub]
    provider:
      context: ai-grid-hub     # where the provider console runs
    tenant:
      url: https://maas.apps.example.com             # tenant gateway
      login-origin: https://keycloak.apps.example.com  # where ag login may type passwords
      identities:
        acme-alice:            # used with --session acme-alice
          username: alice@acme.corp
          password-env: ACME_ALICE_PASSWORD
current-context: local
```

Every setting is described in [configuration](cli/configuration.md). Run `ag` from
the directory holding `.config/`; elsewhere pass `-e PATH`.

## 4. Check it works

```bash
ag list clusters          # provider admin access
ag list realms            # Keycloak admin access
```

## Self-signed test clusters

Tenant commands and `ag query` accept `--insecure` to skip certificate checks. Use
the same choice for `ag login` and the commands that reuse its session. Better:
point `tenant.certificate-authority` at the CA file.

## Private files

`ag` keeps local files next to the config: `.logs/` (audit log), `.state/`
(sessions, ownership receipts) and `.secrets/` (API keys). They are gitignored; keep
them private.
