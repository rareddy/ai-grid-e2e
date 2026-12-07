# Maintaining the docs

User docs are a cookbook, not a manual: readers already know what a realm,
subscription or API key is. Keep pages short and task-first.

- `docs/README.md` is the starting point; `docs/setup.md` installs and configures.
- `docs/cookbook/` holds recipes: a goal, the commands, one line on what to check.
- `docs/cli/` is generated, one page per command: one-line purpose, usage, commented
  examples, a parameters table, short notes. Shared flags live once on
  `docs/cli/common-options.md`; config-file settings on `docs/cli/configuration.md`.
- `docs/python.md` shows the same tasks from Python.
- `docs/dev/` keeps design notes, audits and ADRs; it is not the starting point.
  There are no long per-area guides: behavior a user needs goes in the command
  page notes or a recipe.
- The root `README.md` is for developers and points users to `docs/README.md`.

When adding or changing a command:

1. Update the parser and implementation. Register common flags in `configuration.py`
   rather than copying definitions. Give new arguments descriptive help text.
2. Update the template in `src/ai_grid_e2e/reference_templates/*.md`: a plain-language
   `summary`, `examples` (a line starting with `#` is a comment for the next example;
   every other line must parse), and short bullet notes. Give new arguments help text
   that explains them to a user; it becomes the parameter description. Update the affected cookbook recipe for
   behavior, authentication, configuration, safety or cleanup changes.
   For commands accepting resource files, add a `manifest` object and
   `manifest_options` flags to template frontmatter. Show the same resource shape
   across provisioning, exact reads and cleanup; mutation examples must preview
   with `--dry-run`. Other commands use flag examples; patches retain JSON merge
   examples and inference retains its native request file.
3. Regenerate from the repository root:

   ```bash
   uv run --frozen --extra dev python -m ai_grid_e2e.cli_reference
   ```

4. Review and include the generated Markdown changes with the script change. Check:

   ```bash
   uv run --frozen --extra dev python -m ai_grid_e2e.cli_reference --check
   uv run --frozen --extra dev pytest tests/unit/test_cli_reference.py
   ```

The generator reads the actual argparse tree in `cli.py`, including options defined
by individual command modules. It derives usage, aliases, flags, types, choices,
parser defaults and mutually exclusive argument groups. Reviewed metadata supplies
behavior and runnable command syntax; examples use illustrative resource names.
Shared YAML, precedence, credentials and TLS are documented once through
`reference_templates/configuration.md`. Shared option tables come from the
configuration registry; template notes cover operation-specific behavior.

Generation is offline: it does not read local environment configuration, credentials
or browser state, authenticate, or execute example commands. No new dependency, MCP
server or skill is required. Example validation checks argparse syntax only; it does
not establish that a resource exists or a live workflow passed.

Run the freshness check locally. `--check` writes nothing and fails on
missing, changed or obsolete generated pages. New/removed commands require reviewed
metadata; options without parser help require an explicit description. Options and
defaults cannot silently drift from the parser. Behavioral changes still require
review of the metadata and recipes; the freshness check cannot infer their meaning.

Edit the generator or Markdown templates, rather than generated files in `docs/cli/`.

Keep the example manifests in `examples/resources/` consistent with the supported fields in `resource_files.py`.
Reference tests parse all manifest examples offline. Connection and identity
options belong in the shared registry; execution/consent flags stay outside files.
