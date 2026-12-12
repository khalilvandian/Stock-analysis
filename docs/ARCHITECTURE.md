# Architecture

The project fills a database with free market data every night, computes from it the
numbers every analysis needs, and has Claude write the judgement: one analysis of the market
and one of each watch-list stock. Code then turns numbers and analyses into dated PDFs, a
public web page and an email. Claude interprets; the code computes, renders and delivers.

It is one repository and one Python package (`src/stock_analysis`), with its settings in
`config/`, run in several places that meet in one PostgreSQL database
([`DATABASE.md`](DATABASE.md)). The database is the only store of market data (issue #33):
only the ingest job calls the sources, and everything else reads through
`stock_analysis.data` and `stock_analysis.stocks`. Airflow starts every timed piece
(issues #30, #60, [`ORCHESTRATION.md`](ORCHESTRATION.md)).

The drawn version of this map, with the daily timeline, is [`pipeline.html`](pipeline.html)
(published at https://claude.ai/artifact/A54Gn496CWVif9xdr5fgCi). Keep it matching this page.
Its section "Inside the database, in UML" draws the data path in UML 2.5: an
activity diagram of the nightly run (ingest, build, coverage), an activity diagram of building
the fundamentals (standardise, fill, reconcile, derive), a class diagram of the tables and a
state machine of an ingest task.

| Piece | Runs on | Started by | Code |
|---|---|---|---|
| Airflow | A free Azure VM `airflow-vm` (scheduler, triggerer); UI: Container App `airflow-ui` (scales to zero) | Always on | `orchestration/` ([`ORCHESTRATION.md`](ORCHESTRATION.md)) |
| Ingest job | Azure Container Apps Job `stock-ingest` | Airflow (`stock_nightly`, 22:30 UTC on weekdays), one run per step | `python -m stock_analysis.db ingest`, `build`, `check`, `coverage`, `nightly` ([`INGEST.md`](INGEST.md)) |
| Quotes job | Azure Container Apps Job `stock-quotes` | Airflow (`stock_quotes`, hourly on weekdays) | `python -m stock_analysis.db quotes`; the site's pages read them through `GET /quotes` (`analysis/live.js`) |
| Claude's analysis | A Claude routine; each run is a fresh cloud session | Airflow, through the routine's API, once the night's data is checked | `claude/instructions/nightly_analysis.md` ([`ANALYSIS_RUN.md`](ANALYSIS_RUN.md)) |
| Report job | Azure Container Apps Job `stock-report` | Airflow, after Claude submits | `python -m stock_analysis.report {render,validate,email}` |
| Database | Azure Database for PostgreSQL `stock-db-bk` (and Docker locally) | Always on | `src/stock_analysis/db/` |
| Web API and application | Azure App Service `stock-api-bk` (F1) | An HTTPS request | `api/app.py`, `api/operations.py` ([`APPLICATION.md`](APPLICATION.md)) |
| Report PDFs | Azure Blob Storage `stockreportsbk`, container `reports` (private) | The report job writes; the Pages workflow reads | `stock_analysis.report.store` |
| Site | GitHub Actions + GitHub Pages | Airflow (after the numbers and after the reports), a push to `main` | `analysis/site.py` |
| Analyses by hand | Your PC or a Claude session | You | `claude/tools/` (`uv run python -m claude`), `stock_analysis.stocks` |

```mermaid
flowchart TD
  subgraph Sources[Free data sources]
    Y[Yahoo Finance]; S[SEC EDGAR]; T[TradingView]; E[ECB]
  end
  AF[Airflow<br/>VM airflow-vm]
  J[Ingest job<br/>Container Apps Job]
  DB[(PostgreSQL stock-db-bk<br/>raw, core, out, user, ops)]
  API[Web API and application<br/>App Service F1]
  CL[Claude's analysis<br/>routine, fresh session]
  R[Report job<br/>Container Apps Job]
  B[(Blob storage<br/>report PDFs)]
  PC[Your PC and Claude sessions]
  GH[GitHub Actions]
  P[GitHub Pages site<br/>incl. the Data page]
  M[Report email<br/>Brevo]
  Y & S & T & E --> J --> DB
  AF -.starts.-> J & CL & R & GH
  CL <-->|operations| API <--> DB
  PC <--> DB
  R <--> DB
  R --> B
  R --> M
  B --> GH
  API --> GH
  GH --> P
```

## Layers

```
 1. DATA SOURCES (all free)
    Yahoo Finance       SEC EDGAR                TradingView             ECB
    prices, statements, company facts, full      screener fields, index  FX rates
    earnings dates      filings, bulk data sets  members, watch list
        |                   |                        |                     |
        v                   v                        v                     v
 2. INGEST (src/stock_analysis/ingest, a run of stock-ingest)
    raw_* tables, one row per fetch in raw_fetch, every payload kept (raw_payload)
    for the S&P 500, the watch list's stocks and peers, extra_symbols and the market
    report's instruments (config/market.toml)
        |
        v
 3. BUILD (src/stock_analysis/db/build.py)
    core_company, core_price_daily, core_market_daily, core_fundamental(_ttm),
    core_quality_issue; views v_annual, v_daily, v_earnings, v_tv_latest
        |
        v
 4. NIGHTLY ANALYSES (src/stock_analysis/nightly.py: db nightly)
    the market screener (stage1 -> stage2), each watch-list stock's numbers,
    the market report's numbers -> out_screener_*, out_stock_numbers, out_market_numbers
        |
        v
 5. CLAUDE'S ANALYSIS (through the application, api/operations.py)
    reads the guide, the numbers and earlier analyses; saves one analysis per subject
    -> out_analysis_run, out_analysis
        |
        v
 6. REPORTS AND DELIVERY (src/stock_analysis/report, the stock-report job)
    render: PDFs into Blob storage, out_watchlist_run, out_market_run
    validate: PASS / WARN / FAIL
    email: Brevo, one email per person in user_report_recipient
    the Pages workflow -> analysis/site.py -> GitHub Pages
```

## Module map

### `src/stock_analysis/` (the installable package)

| File | Purpose |
|---|---|
| `stocks.py` | The analyses' view of a stock, from the database: `rows()` (absolute values in $bn, ratios, growth, standard DCF, analysts' target and rating; one row per stock), `history()` (every fiscal year, long format, with each value's source), `statements()`, `closes()`, `monthly_closes()`, `market_closes()`, `earnings()`, `splits()`, `fx_rates()`, `screener_run()`. Values a source other than SEC reports are converted to dollars at the ECB's newest rate. |
| `absolute.py`, `screen.py` | Step 1 (the absolute values of `config/absolute_values.toml`, latest and by fiscal year) and the strict and weighted screens, used by the PDFs and by Claude's tools. |
| `nightly.py` | The nightly analyses (`db nightly`, a step of `stock_nightly`): the market screener, each watch-list stock's numbers (`out_stock_numbers`: row, yearly history, prices, adjusted EPS, peers, next report) and the market report's numbers (`out_market_numbers`), so Claude's analysis and the reports only read them. Also the computations themselves (adjusted EPS, own-history P/E, key numbers, market moves and breadth). |
| `screener/` | The market screener ([SCREENER.md](SCREENER.md)): `stage1.py` (the index members of the newest TradingView snapshot in the database, gaps filled from the core values, Lynch category, rules per category or business type), `stage2.py` (each survivor's cheap price from monthly closes and Yahoo's reported EPS, ranking, technicals, the SEC cross-check), `common.py` (settings, US-dollar columns), `run.py` (both stages, saved in `out_screener_*`; `python -m stock_analysis.screener`). |
| `report/` | The report job (issue #60): `run.py` (render a submitted run), `render.py` (a stock's and the summary's pages, the email body), `market.py` (the market report), `validate.py` (the run's checks), `email.py` (Brevo, one email per person, once per run), `store.py` (Blob storage or a folder); `python -m stock_analysis.report {render,validate,email} RUN_KEY`. |
| `notes_check.py` | The checks on what an analysis says (dated and sourced news, no past event described as coming, coming dates in What to watch); the application refuses an analysis that fails them. |
| `pipeline/` | The pipeline's run log, checks and small actions for Airflow (`ops_pipeline_*`, starting Claude, the checks of each step, the alerts, the audit); standard library, psycopg and httpx only. |
| `data.py` | One way for scripts and Claude to read and write the database (`Data.open()`): named reads, read-only SQL, saving runs, valuations and screener runs; directly on a PC, through the web API in cloud sessions. |
| `watchlist.py` | Reads the watch list from the database (`load`); changes go through the application. |
| `tradingview.py` | Pages through TradingView's public screener endpoint, 2,000 rows a request; `SCREENER_FIELDS`, the fields the ingest keeps for the screener. |
| `ecb.py` | The address of the ECB's reference rates (the ingest fetches them). |
| `db/` | The project database (`docs/DATABASE.md`), on PostgreSQL through SQLAlchemy and psycopg: `__init__.py` (targets from `config/database.toml`, `Database`, migrations: every number not applied yet runs, in order), `migrations/` (numbered SQL files), `raw.py` (raw-layer helpers: store only new or changed rows), `build.py` (rebuilds core from raw), `check.py` (read-only PASS/WARN/FAIL report), `azure.py` (`allow-my-ip`, and `JobFirewall` for an ingest run on Azure), `roles.py` (`create-roles`: `stock_reader`, `stock_writer`), `ping.py` (connection diagnosis), `tunnel.py` (PostgreSQL through an HTTP proxy), `coverage.py` (completeness and quality against `config/coverage.toml`, the daily snapshot); `python -m stock_analysis.db {init,build,check-sample,status,check,ingest,import,reparse,push,coverage,tasks,quotes,nightly} [--target]`. |
| `ingest/` | The ingest job (`docs/INGEST.md`): `job.py` (the task queue, budgets, stops, the run log and lock; the watch list's symbols and the market instruments; earnings due again after a report), `sec.py`, `xbrl.py`, `files.py` (bulk files from `inbox/`), `push.py`, `yahoo.py` (prices, statements, earnings dates, through one client the tests replace), `market.py` (TradingView snapshots of the index and of the watch list, ECB rates), `quotes.py` (the hourly quotes), `common.py`, `notify.py` (starts the Pages workflow when a run ends). |

### `api/` (the web API, deployed as this folder alone)

`app.py` (keys, `/health`, `/quotes`, the general `/query` and `/execute` for the full key)
and `operations.py` (the application under `/app`, [`APPLICATION.md`](APPLICATION.md)).

### `claude/` (what Claude uses; the application never imports it)

`client.py` (the application's client, `python -m claude app ...`), `tools/` (`absolute`,
`peer_screen`, `screen`, `metrics`, each with a description and a test),
`instructions/nightly_analysis.md` (what the nightly session follows), `scratch/` (one-off
scripts, never committed). Rules in [`claude/README.md`](../claude/README.md), checked by
`tests/test_claude_folder.py`.

### `orchestration/` (Airflow)

`dags/` (`stock_nightly`, `stock_analysis`, `stock_quotes`), `plugins/stock_orch/` (starting
Azure job runs, the analysis chain and its wait, the run log calls, GitHub, the firewall
rule), the image (`Dockerfile`) and the local setup (`compose.yaml`).

### `analysis/` (the site)

| File | Purpose |
|---|---|
| `site.py` | Builds the public GitHub Pages site from the database (analyses, runs, screener, coverage) and the PDFs the workflow copies from Blob storage (standard library only). |
| `explore.py` | Exports the ticker explorer's data (issue #20) from the database: `tickers/<SYMBOL>.json` and `tickers/index.json` (standard library only; web API or `stock_analysis.data`). |
| `explorer.js`, `live.js` | The ticker page's charts, and the hourly quotes on the pages, drawn in the browser. |

### `tests/`

`test_absolute.py` (configured columns exist in the rows), `test_metrics.py` (dictionary
complete, `docs/METRICS.md` up to date), `test_screener.py` (TradingView paging,
categories, rules, cheap price, ranking, the Stage 1 to Stage 2 contract),
`test_watchlist.py` (adjusted EPS, P/E history, the site), `test_report.py` (rendering,
validation and the email of a run), `test_notes_check.py`, `test_nightly.py`,
`test_pipeline.py` and `test_pipeline_units.py` (the pipeline's checks, starting Claude;
missing values, splits, currencies, outliers and the SEC cross-check, with a fake database),
`test_data_validation.py`, `test_db.py` (the database: the build rules, trailing twelve
months, the daily as-of view, quality checks, the data interface, the API and the
application; seeded by `seed_files.py`), `test_ingest.py`, `test_quotes.py`,
`test_tunnel.py`, `test_explore.py`, `test_claude_tools.py`, `test_claude_folder.py`.
Airflow's own tests are in `orchestration/tests/` (run in the Airflow image).

## Data flow, source by source

| Source | Fetched by (ingest) | Lands in | Read by |
|---|---|---|---|
| TradingView, index members and screener fields | `tradingview` | `raw_tv_constituent` (`v_tv_latest`), `core_company`, `core_index_member` | `stage1.py`; the rows' forward EPS, beta, analysts' target and rating |
| TradingView, the watch list's symbols outside the index | `tradingview_watchlist` | the same | the same |
| SEC company facts, full filings, data sets | `sec_companyfacts`, `sec_xbrl`, `db import` | `raw_sec_*` | `core_fundamental`, the rows, the history, Stage 2's SEC check |
| Yahoo statements | `yahoo_statements` | `raw_yahoo_statement` | `core_fundamental` (gaps SEC leaves) |
| Yahoo daily prices | `yahoo_prices` | `raw_yahoo_price` | `core_price_daily`: every price, P/E history, breadth |
| Yahoo prices of indices, ETFs, rates, commodities | `yahoo_market` | `raw_yahoo_price` | `core_market_daily`: the market report |
| Yahoo earnings dates | `yahoo_earnings` | `raw_yahoo_earnings` (`v_earnings`) | Adjusted EPS, own-history P/E, entry prices, Stage 2's adjusted cheap price |
| ECB reference rates | `ecb_rates` | `raw_ecb_rate` | Dollar conversions (`stocks.fx_rates`) |
| Claude's analyses | (the application) | `out_analysis` | The PDFs, the site, the email, the next run |

## Where state lives

| Place | Committed | What it holds | Written by |
|---|---|---|---|
| `config/` | Yes | Settings: absolute values, screener rules, metrics dictionary, market instruments, ingest, coverage, pipeline | People and Claude, by hand |
| Azure Database for PostgreSQL `stock-db-bk` | No | Everything: raw data, the cleaned core, the nightly numbers, the screener runs, the watch list and its changes, who gets the email, Claude's analyses and guide, the report runs, the job's queue, the pipeline's and the application's logs, the daily coverage snapshots | The ingest job, the report job, the application |
| Azure Blob Storage `stockreportsbk/reports` | No | The report PDFs, by subject and date | The report job |
| Docker volume `stock-db` | No | The local PostgreSQL database (`compose.yaml`, target `local`) for development and tests | `db ingest`, `db import`, `build`, the tests |
| `inbox/` | No | Files downloaded by hand, waiting for `db import` | You |
| `analyses/` | Yes | The PDFs and notes of the old evening session, until the clean-up | Nothing any more |
| `reports/` | Yes | Numbered reports | Claude |
| `docs/` | Yes | This documentation; `METRICS.md` is generated | Claude; `python -m claude metrics doc` |
| `_site/` | No | The built web site | `site.py` (locally or in the Pages workflow) |
| Cloud environment settings | No (never in the repository) | `STOCK_API_URL`, `SEC_USER_AGENT`, the API key as a network secret (the full key in Babak's environment, the nightly key in the routine's) | Babak, in the environment's settings |
| Azure job secrets, VM settings, App Service settings, GitHub secrets | No | Database passwords, `SEC_USER_AGENT`, `BREVO_API_KEY`, `WATCHLIST_EMAIL_FROM`, `GITHUB_DISPATCH_TOKEN`, `CLAUDE_ROUTINE_*`, `STOCK_API_KEY`, `NIGHTLY_API_KEY` | The `deploy/` scripts from `.env`; Babak in GitHub's settings |

## Design principles

1. **Absolute values first.** Every analysis starts with price, market value, DCF fair value,
   debt (total, net, short-term, long-term), cash, revenue, EBITDA, net income, EPS,
   operating cash flow, capex and free cash flow, and their yearly history. Ratios, scores and
   rankings come after, never instead, because they hide information. The list is
   `config/absolute_values.toml`; the screener's tables also lead with absolute values.
2. **One way in for data.** Only the ingest job calls the sources; everything else reads the
   database. A value an analysis needs and the database lacks is added to the ingest.
3. **Two separate screener stages.** Stage 1 judges the financial statements and ignores the
   price. Stage 2 judges only the price, and only for Stage 1's survivors, and refuses to run
   if a column it needs is missing (`stage2.NEEDS`). Either can change without the other.
4. **Every run is kept.** Every analysis run, every analysis, every report run and every
   change to the watch list, the email list and the guide is a row; PDFs are stored by date.
   It is a list of dated analyses.
5. **Claude interprets, through the application.** The nightly session computes nothing and
   delivers nothing: it reads the numbers, writes its analysis and submits, through checked
   and logged operations with its own key. Everything that needs no judgement is code that
   Airflow runs.
6. **Free data sources.** Yahoo Finance, SEC EDGAR, TradingView's public screener and the
   ECB. No paid plan is needed.
7. **No secrets in the repository.** It is public. Keys and email addresses live in
   settings outside it (and the email list in the database); docs and code name only the
   variables.
8. **Tests never hit the network.** HTTP is mocked with `respx`; the database tests use a
   local PostgreSQL; everything else is tested on small hand-made frames.
9. **The code is the source of truth for numbers; Claude's analyses are the source of truth
   for judgement.** PDFs combine both, and each states the dates of its numbers and of the
   analysis.
