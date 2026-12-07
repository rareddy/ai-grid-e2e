# AI Grid E2E

End-to-end tests for AI Grid and `ag`, the command line used to drive a Grid by hand,
from scripts and from pytest.

**Using `ag`? Start at [docs/README.md](docs/README.md).**

## Development

Python 3.11+ and `uv`:

```bash
uv sync --frozen --extra dev --extra ui
uv run --frozen --extra dev --extra ui ruff check .
uv run --frozen --extra dev --extra ui ruff format --check .
uv run --frozen --extra dev --extra ui mypy
uv run --frozen --extra dev --extra ui python -m ai_grid_e2e.cli_reference --check
uv run --frozen --extra dev --extra ui pytest tests/unit --junitxml=reports/unit.xml
```

- Command pages in `docs/cli/` are generated: edit `src/ai_grid_e2e/reference_templates/`
  and run `python -m ai_grid_e2e.cli_reference`. See [reference maintenance](docs/dev/cli-maintenance.md).
- Tests: [tests/README.md](tests/README.md) and the [test execution plan](tests/test-execution-plan.md).
- Design notes, API audits and ADRs: [docs/dev/](docs/dev/), starting with the
  [architecture](docs/dev/architecture.md).
- Project rules and decisions for contributors and agents: [AGENTS.md](AGENTS.md).

```text
src/ai_grid_e2e/   Library and ag CLI
tests/             Unit tests now; functional and scenario suites as they are added
docs/              User docs (start at docs/README.md); docs/dev/ for maintainers
examples/          Sample config, request and resource files
.config/ .logs/ .state/ .secrets/   Private local files (gitignored)
```
