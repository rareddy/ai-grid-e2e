# ag: AI Grid command line

`ag` manages an AI Grid from the terminal, kubectl style: `ag VERB RESOURCE [NAME]`.

**Start here:** [set up ag](setup.md), then pick a recipe.

## Cookbook

| I want to… | Recipe |
| --- | --- |
| Onboard a company: realm, organization, groups, users | [Onboard a company](cookbook/onboard-a-company.md) |
| Deploy a model and give a company access to it | [Models and subscriptions](cookbook/models-and-subscriptions.md) |
| Sign in as a tenant user, get an API key, call a model | [Tenant user: keys and inference](cookbook/tenant-user.md) |
| See who used what | [Usage](cookbook/usage.md) |
| Run ag from scripts or CI | [Scripting and CI](cookbook/scripting.md) |
| Tear everything down | [Cleanup](cookbook/cleanup.md) |
| Use the same operations from Python or pytest | [Python](python.md) |

## Reference

- [All commands](cli/README.md): one page per command with examples and parameters.
- [Common options](cli/common-options.md): flags shared by many commands.
- [Configuration file](cli/configuration.md): `.config/ai-grid.yaml` settings.

## Rules that apply everywhere

- **Preview first.** Commands that change something show a preview; add `--apply` to do it.
- **Deletes need confirmation.** Unattended deletes take the exact `--confirm-KIND` value the preview prints.
- **No prompts unless asked.** Add `-i` to be prompted; without it, everything comes from flags and the config file.
- **Output.** Tables by default; `-o json`, `-o yaml` or `-o name` for scripts. Exit code 0 = success, 1 = error.
- **Who you are.** Provider commands use the provider admin. Tenant commands (`api-key`, `--as tenant`) use the user signed in with `ag login`. Realm, user and group commands use the Keycloak admin.
