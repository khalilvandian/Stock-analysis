# Documentation

This folder describes how the project is built, what its parts are, how to run it and why
it is the way it is. The project rules every Claude session follows are in
[`CLAUDE.md`](../CLAUDE.md); the analyses themselves are in [`reports/`](../reports/README.md).

## Start here

1. Read [`CLAUDE.md`](../CLAUDE.md): absolute values first, Claude's analysis, the report rules.
2. Set up the environment with [`SETUP.md`](SETUP.md), then run `uv sync` and `uv run pytest`.
3. Read [`ARCHITECTURE.md`](ARCHITECTURE.md) for the layers and where every file fits.
4. Read [`ENTITIES.md`](ENTITIES.md) for the data sources, the watch list and the reports.
5. To analyse one stock, follow "Single-stock analysis" in [`PROCESSES.md`](PROCESSES.md).
6. To screen the market, run `uv run python -m stock_analysis.screener` and read [`SCREENER.md`](SCREENER.md).
7. Claude's nightly analysis is [`ANALYSIS_RUN.md`](ANALYSIS_RUN.md); the operations it (and
   anyone editing the watch list or the email list) uses are [`APPLICATION.md`](APPLICATION.md).
8. Before changing a rule or a default, check [`DECISIONS.md`](DECISIONS.md) for why it is set that way.
9. When something breaks, start with the troubleshooting table in [`OPERATIONS.md`](OPERATIONS.md).
10. How the database is filled and how complete it is: [`INGEST.md`](INGEST.md) and [`COVERAGE.md`](COVERAGE.md).
11. How the nightly pieces are tied together, logged and watched: [`ORCHESTRATION.md`](ORCHESTRATION.md).
12. Before every commit: `uv run ruff check . && uv run ruff format --check . && uv run pytest`.

## Index

| Document | What it covers |
|---|---|
| [`README.md`](README.md) | This index and the start-here list |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | The design: layers, module map, data flow, where state lives, design principles |
| [`ENTITIES.md`](ENTITIES.md) | Data sources, absolute values, metrics, watch list, Lynch categories, screener types, reports, dated analyses, site, email, schedule, file formats |
| [`PROCESSES.md`](PROCESSES.md) | Every process step by step with the exact commands |
| [`SCREENER.md`](SCREENER.md) | Full reference of the two-stage market screener: every rule, threshold and source |
| [`DECISIONS.md`](DECISIONS.md) | Dated decision log: what was decided, by whom and why |
| [`OPERATIONS.md`](OPERATIONS.md) | Running and changing things, troubleshooting, test policy, the pre-commit check |
| [`SETUP.md`](SETUP.md) | Setting up a Claude Code on the web workspace for this repository |
| [`ANALYSIS_RUN.md`](ANALYSIS_RUN.md) | Claude's analysis run (issue #60): what Airflow, Claude and the report job each do, extra runs, failures, the switch |
| [`APPLICATION.md`](APPLICATION.md) | The application's operations (issue #60): the two keys, every check, the watch list, the email list, the guide, the log |
| [`EVENING_RUN.md`](EVENING_RUN.md) | The old evening session, replaced by `ANALYSIS_RUN.md` (removed in the clean-up) |
| [`INGEST.md`](INGEST.md) | The scheduled ingest job (issue #18): sources, budgets, backfill and maintenance, the Azure Container Apps Job |
| [`ORCHESTRATION.md`](ORCHESTRATION.md) | The pipeline (issues #30, #60): the Airflow DAGs `stock_nightly`, `stock_analysis` and `stock_quotes`, their checks, run log, alerts and audit |
| [`COVERAGE.md`](COVERAGE.md) | What complete data means, the quality metrics, and the site's Data page |
| [`DATABASE.md`](DATABASE.md) | The PostgreSQL database (issue #16): commands, targets, the check, raw, core, user and out layers, UML diagram, items, build rules |
| [`METRICS.md`](METRICS.md) | The metrics dictionary, generated from `config/metrics.toml` (do not edit by hand) |

Nothing in this repository is investment advice.
