# Scripting and CI

## Unattended runs

- Never pass `-i`; give every value as a flag or in the config file.
- Changes need `--apply`; deletes also need `--confirm-KIND TARGET`.
- Passwords and tokens come from environment variables named in the config
  (`password-env`, `token-env`), never from flags.

```bash
export ACME_ALICE_PASSWORD="$ALICE_PASSWORD_FROM_CI"
ag login --session acme-alice
ag create api-key ci-key --session acme-alice --subscription SUB_ID \
  --secret-file "$WORKSPACE/ci.key" --apply
ag query acme-smollm2 --api-key-file "$WORKSPACE/ci.key" --request-file examples/hello.json
ag logout --all
```

## Output for scripts

```bash
ag get model acme-smollm2 --as provider -o json | jq .status
ag list organizations -o name             # organization/acme-corp
```

- stdout carries only the result; prompts, previews and errors go to stderr.
- Exit code 0 on success (including "unchanged" and previews), 1 on any error, 130 on Ctrl-C.
- `ag query` prints the model's JSON response as is.

## YAML files

Most create, get, patch and remove commands accept a kubectl-style file:

```bash
ag create -f examples/resources/subscription.yaml --dry-run
ag deploy -f examples/resources/model.yaml --apply
ag get -f examples/resources/model.yaml --as provider -o json
```

See `examples/resources/` for one file per kind.

## Replay a command

Every run is logged to `.logs/ag-YYYY-MM-DD.log` (no secrets). To print the
resolved command lines:

```bash
jq -r 'select(.event == "execution") | .replay_command' .logs/ag-*.log
```

## Separate workspaces

Set absolute `AG_STATE_DIR`, `AG_SECRETS_DIR`, `AG_AUDIT_DIR` and
`AG_BROWSER_SESSION_DIR` per job, and pass `-e /path/to/ai-grid.yaml`.
