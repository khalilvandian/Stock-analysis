# Operations

How to run and change things day to day, what to do when something breaks, and the test
policy. The step-by-step processes are in [`PROCESSES.md`](PROCESSES.md).

## Running things

| Task | Command |
|---|---|
| Install or update the environment | `uv sync` |
| A stock's or the market's stored numbers | `uv run python -m claude app numbers GOOGL` (or `market`) |
| An extra analysis (Airflow runs it within 15 minutes) | `uv run python -m claude app request analysis [SUBJECT ...] --reason "..."` |
| The watch list, who gets the email, the guide | `uv run python -m claude app watchlist` / `recipients` / `guide` ([`APPLICATION.md`](APPLICATION.md)) |
| Market screener | `uv run python -m stock_analysis.screener` |
| The nightly analyses (screener, watch list and market numbers) | `uv run python -m stock_analysis.db nightly` |
| A run's reports by hand (PDFs into `STOCK_REPORTS_URL`, else `.cache/reports`) | `uv run python -m stock_analysis.report render RUN_KEY` |
| Check a run's reports | `uv run python -m stock_analysis.report validate RUN_KEY` |
| Build the site locally | `python analysis/site.py _site` |
| Export the ticker explorer's data | `uv run python analysis/explore.py OUT_DIR [--symbols NVDA,NEE]` |
| Email a run's reports (only to those who haven't had it) | `uv run python -m stock_analysis.report email RUN_KEY` |
| Absolute values of any company | `uv run python -m claude absolute [--history] TICKERS` |
| How fresh the database is | `uv run python -c "from stock_analysis.data import Data; print(Data.open().status())"` |
| Regenerate the metrics doc | `uv run python -m claude metrics doc` |
| Pre-commit check | `uv run ruff check . && uv run ruff format --check . && uv run pytest` |

### Caches

There are none to manage: every number is in the database, refreshed by the ingest job, and
the PDFs are in Blob storage. A run rendered on a PC without `STOCK_REPORTS_URL` writes its
PDFs to `.cache/reports` (not committed).

### Where to change things

| To change | Edit | Then |
|---|---|---|
| A watch-list stock, peer group, target P/E or stakes | `uv run python -m claude app watchlist-set SYMBOL --reason "..." [...]` (or `watchlist-remove`, `watchlist-undo`) | The next night's numbers and analysis use it; a new stock is fetched by the next ingest |
| Who gets the report email | `uv run python -m claude app recipient-add EMAIL --reason "..."` (or `recipient-remove`) | The next run's email |
| Claude's verdict, summary, risks, news | Written by Claude's analysis every night; for an extra one, `app request analysis SUBJECT --reason "..."` | Airflow renders, emails and publishes it |
| What every run must know (Babak's preferences, valuation methods, past mistakes) | The standing guide: `app guide` > edit > `app guide-set FILE.md --reason "..."` | The next run reads it |
| A screener threshold, rule set, category test or universe | `config/screeners.toml` | `PROCESSES.md` section 12 |
| The absolute values list | `config/absolute_values.toml` | `PROCESSES.md` section 13 |
| A metric | `config/metrics.toml` | Regenerate `docs/METRICS.md` |
| The market report's indices, sector ETFs and other instruments | `config/market.toml` (Yahoo symbols and labels) | The next ingest fetches a new one (`yahoo_market`) |
| A company the database should follow besides the S&P 500 and the watch list | `extra_symbols` in `config/ingest.toml` | The next ingest fetches it |
| The analysis session's steps | `claude/instructions/nightly_analysis.md` | The next run reads it from `main` |
| Run times | The DAGs' schedules in `orchestration/dags/` ([`ORCHESTRATION.md`](ORCHESTRATION.md)); `TIMEZONE` in `stock_analysis/watchlist.py` for the PDFs' names | Merge to `main` |

## Deployment

Everything on `main` deploys itself through GitHub Actions; nothing is deployed from a branch.

| Workflow | When | What |
|---|---|---|
| `ingest-image.yml` | A push to `main` changing `src/`, `config/` or the dependencies | The jobs' image `stock-analysis-ingest`; each job run pulls the newest |
| `airflow-image.yml` | A push changing `orchestration/`, `stock_analysis.pipeline` or `config/` | The Airflow image `stock-airflow` |
| `report-image.yml` | A push changing `src/`, `config/`, the dependencies or `Dockerfile.report` | The report job's image `stock-report` (with Chromium); each job run pulls the newest |
| `deploy.yml` | After either build, or a push changing `api/`, the migrations or `deploy/airflow/` | The migrations (as the server's admin, through a firewall rule for the runner, removed at the end), the web API, a new revision of the Airflow UI app, and Airflow on the VM (through Azure's run-command: the compose file, the new image, the metadata schema, a restart) |
| `pages.yml` | A push changing the site, or Airflow's `publish_site` | The public site |

GitHub signs in to Azure with OpenID Connect, so no Azure password is stored in GitHub. The
app registration `stock-analysis-deploy` may act only from this repository's `main` branch,
as Contributor on `stock-rg`. Set it up once with
`powershell -ExecutionPolicy Bypass -File deploy\github-oidc.ps1` (signed in to Azure and
`gh`). It also stores the repository secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`,
`AZURE_SUBSCRIPTION_ID` and `STOCK_SERVER_DB_PASSWORD`. Without them, `deploy.yml` warns and
deploys nothing.

Creating the pieces the first time stays by hand, once: `deploy\ingest-job.ps1`,
`deploy\quotes-job.ps1` and `deploy\airflow.ps1` ([`ORCHESTRATION.md`](ORCHESTRATION.md),
"Going live"), and `deploy\report-job.ps1` ([`ANALYSIS_RUN.md`](ANALYSIS_RUN.md), "The
switch").

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| A PDF or the email shows yesterday's (or older) prices | The scripts read the database, which the ingest fills after the US close; an older date means the night's ingest failed | Check `ops_run` and the job's log; the next run catches up |
| `RuntimeError: X is not in the database yet` from `db nightly` | A stock just added to the watch list: the ingest fetches it on its next run | Wait for the night's ingest (or run `db ingest` for it) |
| `The TradingView snapshot ... lacks [...]` from the screener | The snapshot predates a field added to `tradingview.SCREENER_FIELDS` | The next ingest stores it; meanwhile the market report uses the last screener run |
| Yahoo: `401 Invalid Crumb`, `Unauthorized`, empty frames, or "No price data" | yfinance's cookie and crumb handshake failed, or Yahoo changed its interface | Make sure `fc.yahoo.com`, `query1` and `query2.finance.yahoo.com` are allowed; retry; update yfinance (`uv lock --upgrade-package yfinance && uv sync`) and run the tests |
| Yahoo: `Too Many Requests` or `YFRateLimitError` in the ingest | Heavy use | The group stops for the run and the tasks stay due; the next run goes on |
| SEC: HTTP 403 | No or generic `User-Agent`; SEC blocks unidentified automated clients | Set `SEC_USER_AGENT` to `<project name> <contact>` in the cloud environment (never commit the contact) |
| SEC: market value 25x too low after a split | Share counts filed before a split | The build records each value's split factor (`core_fundamental.split_factor`); check the split is in the prices (`core_price_daily.split_ratio`) |
| TradingView: HTTP 400, or a column of blanks | The unofficial endpoint renamed or dropped a field | Find the field on tradingview.com/screener, update `tradingview.SCREENER_FIELDS` (and `stage2.NEEDS`, `screen_common.USD_FIELDS`, `config/metrics.toml` sources if used there), run `uv run pytest tests/test_screener.py` |
| TradingView: far fewer companies than expected | Index code or filters changed, or one market failed | Check `[universe]` in `config/screeners.toml`; rerun with `--refresh` |
| Stage 2: "Stage 1 output lacks [...]" | A column Stage 2 needs isn't in the TradingView snapshot | Add the field to `tradingview.SCREENER_FIELDS`; the next ingest stores it |
| `check_nightly` fails: numbers missing for a stock or the market | The nightly analyses failed in part (the `nightly` task's log) | Fix the cause; `uv run python -m stock_analysis.db nightly --target server-writer` runs them by hand, or clear `nightly` in Airflow |
| Claude didn't submit, or an analysis was refused | See [`ANALYSIS_RUN.md`](ANALYSIS_RUN.md), "When something goes wrong" | Open the session's address from the alert |
| The application answers 401 or 403 | Missing or wrong key; or the nightly key on a route it doesn't have (the recipients, the general SQL) | Check `STOCK_API_KEY` / `NIGHTLY_API_KEY` in `.env`, on `stock-api-bk`, and in the cloud environment's network secret |
| The `validate` step reports FAIL | A report or the data behind it is broken (a missing PDF, an inconsistent screener row, a broken identity) | Read the step's log; fix the cause; clear `render` and the tasks after it |
| Market report says the screener's data is older than the prices | The night's screener failed (`screener_error` in the nightly summary); the report used the last run | Fix the cause; `db nightly` reruns it |
| `RuntimeError: No Chrome or Chromium found` | No browser for the PDFs | Set `CHROME_PATH`, or install Chromium |
| Brevo: 401 "Key not found" or "unauthorized" | Wrong or missing `BREVO_API_KEY` | Check the key in `.env` and rerun `deploy\report-job.ps1` |
| Brevo: 401 "unrecognised IP address" | Brevo's "authorized IPs" blocking; the job's IP changes | In Brevo, Security, Authorized IPs: turn the blocking off |
| Brevo: 400 about the sender | `WATCHLIST_EMAIL_FROM` is not a verified sender | Verify the sender in Brevo, or fix the setting (`Name <address>`) |
| `No recipient: add one with python -m claude app recipient-add` | Nobody on the email list | `app recipient-add EMAIL --reason "..."`, then clear `email` |
| Pages workflow fails at deploy, or the site is not updated | Pages is not set to deploy from Actions, or the push didn't touch the workflow's paths | GitHub, Settings, Pages, Build and deployment, Source: **GitHub Actions** (one time). Run the workflow by hand from the Actions tab |
| `uv sync` or downloads fail with "certificate verify failed" | A TLS-inspecting proxy in the cloud environment | Use the system trust store: `UV_SYSTEM_CERTS=true` (older uv: `UV_NATIVE_TLS=true`, now deprecated), or point `SSL_CERT_FILE` (and `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` for requests and yfinance's curl backend) at the proxy's CA bundle. Never turn verification off |
| Ingest: `skipped`, "another ingest is running" | A run holds the database lock (an overrun, or a second copy started by hand) | Wait for it; `ops_run` shows it. A run killed part-way is marked `failed` by the next one |
| Ingest: a group "stopped: rate limited" | Yahoo throttled, or SEC refused (403: no `SEC_USER_AGENT`) | Nothing for Yahoo: the next run carries on. For SEC set `SEC_USER_AGENT`. Lower the budget in `config/ingest.toml` if it happens every run |
| Ingest: many tasks `error` | One cause, usually: read `last_error` (`SELECT source, last_error, COUNT(*) FROM ops_task WHERE status = 'error' GROUP BY 1, 2`) | Fix it; failed tasks retry on their own (6 hours, doubling, at most a day), or now with `ingest --due-now SOURCE` |
| `deploy\ingest-job.ps1`: "'Job' resources are not supported on express environments" | The environment was created in Express mode (the newer CLI's default) | Delete the empty environment (`az containerapp env delete -n stock-jobs-env -g stock-rg --yes`) and rerun the script, which creates it with `--environment-mode WorkloadProfiles` |
| Azure job run fails at once with a connection timeout | The firewall rule `ingest-job` was not set: the job's identity lost its role, or `AZURE_SUBSCRIPTION_ID` is missing | Rerun `deploy\ingest-job.ps1`; check the run's log in the job's Log Analytics workspace |
| Data page says "No coverage snapshot yet" or is a day old | The repository secret `STOCK_API_KEY` is missing, or the API or the night's run failed | Add the secret; check `ops_run`; run the Pages workflow by hand |
| Explorer pages say "No explorer data in this build" | The export failed or found no source (`STOCK_EXPLORE`, `STOCK_API_KEY`); the workflow log has `explorer: export failed (...)` | Fix the API or the secret; run the Pages workflow by hand |
| `git push` refused | The GitHub connection lapsed | Reconnect GitHub for Claude (see `SETUP.md`, section 5) |

## Test policy

- **Tests never hit the network.** HTTP made with `httpx` is mocked with `respx`
  (the TradingView tests, the ingest's sources); the Yahoo client is replaced by a fake; the
  database tests use the local Docker PostgreSQL (`STOCK_TEST_PG_URL` picks another
  database, e.g. when two sessions test at once) and code that reads the database is
  otherwise tested with a small fake.
- **Tests guard the contracts between parts:** configured absolute values exist in the
  rows (`test_absolute.py`); every metric is complete and `docs/METRICS.md` is up to
  date (`test_metrics.py`); every configured screener rule is known and Stage 2 refuses
  Stage 1 output without its columns (`test_screener.py`); the application accepts what it
  should and refuses the rest, with every reason (`test_db.py`, `test_app_*`); a run's
  reports, their checks and the email (`test_report.py`); missing values,
  splits, currencies and cross-checks between sources (`test_pipeline_units.py`).
- A known bug can be pinned with `pytest.mark.xfail(strict=True)` and a reason saying what is
  wrong; when the bug is fixed the test starts passing, fails as "XPASS", and the mark must
  be removed.
- A new feature gets a test in the same style: a small frame in, the expected frame out.

**Before every commit:**

```bash
uv run ruff check . && uv run ruff format --check . && uv run pytest
```

Ruff settings are in `pyproject.toml` (line length 100, Python 3.11, rules E, F, I, UP, B).
To fix formatting: `uv run ruff format .`.

## Secrets

The repository is public. Never write an API key, a token or an email address into code,
docs, notes, reports or commit messages. Refer to the variables by name:
`SEC_USER_AGENT`, `BREVO_API_KEY`, `WATCHLIST_EMAIL_FROM`, `WATCHLIST_EMAIL_TO` (the alerts),
`STOCK_API_KEY`, `NIGHTLY_API_KEY`, `CLAUDE_ROUTINE_URL`, `CLAUDE_ROUTINE_TOKEN`,
`GITHUB_DISPATCH_TOKEN` and the database passwords. The report email's addresses are in the
database only. The jobs' secrets live in the Azure jobs, set by the `deploy/` scripts from
`.env`; the API keys are App Service settings; the routine's are on the Airflow VM. Set them in
the cloud environment's settings, or in a local `.env` (ignored by git, template in
`.env.example`).
