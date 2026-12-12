# The nightly pipeline (orchestration)

Issues #30 and #60. Apache Airflow 3 runs every timed piece of the project as a task: it starts each
Azure job run, checks what the run stored, logs every step in the database, and emails an
alert when a step fails or never happens. Before this, each piece ran on its own clock and
nothing noticed when one stopped. In November 2026 the evening routine was switched off for
three weekdays without anyone noticing.

**Claude's analysis** (issue #60) is one of the tasks: once the night's data is checked,
Airflow opens an analysis run and starts the Claude routine through its API. Claude works
only through the application's operations ([`APPLICATION.md`](APPLICATION.md)) and submits
the run; Airflow then renders, checks and emails the reports and rebuilds the site. A night
commits nothing to the repository.

One thing stays outside Airflow on purpose: the **audit** (`pipeline-watch.yml`), which has
to work when Airflow is down.

The diagrams are in [`pipeline.html`](pipeline.html), section "The nightly pipeline, in
UML": the night and the hourly quotes as activity diagrams, the state machine of a run, and
the deployment on Azure.

## The DAGs

### `stock_nightly`: weekdays from 22:30 UTC

```
start → fetch → check_fetch → build → check_build, then in parallel:
    quality                                                              ─┐
    coverage ─────────────────────┐                                       │
    nightly → check_nightly ──────┴→ publish_site                         ├→ finish
                    └─────────────┐                                       │
    check_prices → mark_ready ────┴→ session_day → start_claude           │
        → wait_for_analysis → render → validate → email → check_report    │
        → publish_reports                                                ─┘
```

| Task | Runs | Passes when | Fails when |
|---|---|---|---|
| `start` | Opens the run log: a row in `ops_pipeline_run` (status `running`) | The row exists | The database can't be reached (retried) |
| `fetch` | A run of the Azure job `stock-ingest`: `db ingest --no-build --no-site` (the sources into the raw layer) | The run succeeds | The run fails (retried once as a new run) |
| `check_fetch` | SQL: the newest row in `ops_run` since the start | `ok` or `partial` | None, or `failed` |
| `build` | A run of `stock-ingest`: `db build` (the core layer, from what changed) | The run succeeds | The run fails (retried once) |
| `check_build` | SQL: the newest row in `core_build` since the start | `ok` | None, or `failed` (with the error) |
| `quality` | A run of `stock-ingest`: `db check` | No FAIL | Any FAIL (the database's own checks) |
| `coverage` | A run of `stock-ingest`: `db coverage` (the Data page's snapshot) | The run succeeds | The run fails |
| `nightly` | A run of `stock-ingest`: `db nightly` (the screener, each watch-list stock's numbers, the market numbers) | Every part succeeds | Any part fails: the command exits 1 |
| `check_nightly` | SQL: a screener run, the market numbers, and numbers for every watch-list stock stored since the start | All there | Something missing (named) |
| `publish_site` | GitHub's API: start the Pages workflow | GitHub accepts it | No `GITHUB_DISPATCH_TOKEN`, or GitHub refuses |
| `check_prices` | SQL: each current S&P 500 member's newest price in `core_price_daily` | At least 95% have the last US close | Fewer: the prices are stale |
| `mark_ready` | Sets the run to `ready`: the data is checked | Always | The database can't be reached |
| `session_day` | Was there a US session today? The run's trading day (the last close when it started) is the day it started | Yes: the analysis follows | — (after an NYSE holiday the analysis steps are skipped and the night still finishes `ok`) |
| `start_claude` | Opens the analysis run (`out_analysis_run`: the market, the watch list's stocks, the summaries) and starts the Claude routine (`CLAUDE_ROUTINE_URL`, `CLAUDE_ROUTINE_TOKEN`) with `mode`, `run_key` and `trading_day`; keeps the session's address | The routine answered with a session | No settings, or the routine refused (a busy or silent service is retried). Not started again for a submitted run, or while a session started less than `wait_hours` ago is on it |
| `wait_for_analysis` | In the triggerer, every 5 minutes: has Claude submitted the run? | Submitted | Not submitted 4 hours after Claude was started (`[analysis]` in `config/pipeline.toml`): the alert names what is missing and the session's address |
| `render` | A run of the Azure job `stock-report`: `render RUN_KEY` (the PDFs into Blob storage) | The run succeeds | The run fails |
| `validate` | A run of `stock-report`: `validate RUN_KEY` | No FAIL in the reports | A FAIL (no retry) |
| `email` | A run of `stock-report`: `email RUN_KEY`, one email per person on the list, once per run | The run succeeds | The run fails |
| `check_report` | SQL: the run was rendered and emailed, and nothing failed on the way | All made, none failed | A report could not be made, or a check behind the reports failed. The email has gone out listing it; this sends the alert |
| `publish_reports` | The Pages workflow again: the site with the new analyses and PDFs | GitHub accepts it | As `publish_site` |
| `finish` | Sets the run to `ok` (a run already `failed` stays `failed`) | Every branch passed or was skipped (a holiday) | — |

### `stock_analysis`: an extra analysis, every 15 minutes

```
take_request → start → choose ─→ recompute → check_nightly ─┐
                          └──→ numbers_as_stored ────────────┴→ start_claude → ... → publish_reports → finish
```

`take_request` takes the oldest run request not taken yet (`ops_run_request`, made with
`python -m claude app request ...` or `POST /app/requests`, by Claude or Babak) and marks it
with the run. With nothing waiting, the run stops there: every later task is skipped and the
run log gets no row. Started by hand ("Trigger DAG" in the UI), it makes its own request from
the trigger's settings: `subjects` (empty: all), `kind` and `reason`. Kind `recompute` runs
`db nightly` again (on the `stock-ingest` job) before Claude starts; kind `analysis` uses the
numbers stored. The rest is the same chain as the night's (`stock_orch.steps`). One run at a
time: a request waits for the run before it.

### `stock_quotes`: 5 minutes past every hour, Monday to Friday

`start → quotes → check_quotes → finish`. `quotes` is a run of the Azure job `stock-quotes`
(`db quotes`). `check_quotes` passes when the run stored its quotes, or found the same
prices as last time (the market is closed), and fails on an error.

### Rules for every task

- **Job runs:** a task starts one run through Azure Resource Manager's API, with its own
  command (the job's image, environment and secrets stay as configured), then waits in the
  triggerer (deferred), so no task slot is held while it waits. A failed run fails the task;
  a retry is a new run. The jobs have **no schedule of their own**, and there is **no
  fallback**: a failure should show.
- **Checks** are a few milliseconds of SQL inside Airflow (`stock_analysis.pipeline`, which
  needs only psycopg and httpx). A failed check fails at once, with no retry.
- **Any failure** marks the run `failed`, writes the step's row, and emails
  `PIPELINE_ALERT_TO` (else `WATCHLIST_EMAIL_TO`) through Brevo, with a link to the step's
  log. Alerts go straight from Airflow, so they still go out when Azure is the thing failing.
- **The database firewall:** every command a job runs opens its own rule for its run
  (`ingest-job`, `build-job`, `coverage-job`, `check-job`, `nightly-job`, `quotes-job`), so
  runs going at the same time never remove each other's access.

## The audit

`pipeline-watch.yml` runs on GitHub Actions every 3 hours (at :20) and reads the run log
through the web API: `python -m stock_analysis.pipeline audit`. It checks:
- the last trading day's `stock_nightly` run finished `ok`, once it should be over (8 hours
  after the close). A trading day before Airflow's go-live (`live_from` in
  `config/pipeline.toml`, 2026-11-19) has no run by design and passes;
- on weekdays, an `ok` `stock_quotes` run in the last 2 hours;
- no run request has waited more than an hour (`stock_analysis` takes them every 15 minutes).

A failed check fails the workflow, and GitHub emails the repository owner.

## The run log

Two tables (migration `011`, [`DATABASE.md`](DATABASE.md)):

- `ops_pipeline_run`: one row per DAG run: `pipeline` (`stock_nightly`, `stock_analysis`, `stock_quotes`),
  `run_key` (Airflow's run id), `run_date` (the trading day), `started_at`, `ready_at`,
  `finished_at`, `status` (`running` → `ready` → `ok`, or `failed`), `host`.
- `ops_pipeline_step`: one row per step and run: `status` (`ok`, `waiting`, `failed`), the
  time and a JSON `detail` (what the check found, which job run).

```sql
SELECT r.pipeline, r.run_date, r.status, s.step, s.status, s.at, s.detail
FROM ops_pipeline_run r JOIN ops_pipeline_step s USING (run_id)
ORDER BY r.run_id DESC, s.at;
```

## Claude's analysis

Airflow starts it; it has no schedule of its own (issue #60). The routine's instructions are
[`claude/instructions/nightly_analysis.md`](../claude/instructions/nightly_analysis.md); the
payload Airflow sends holds `mode: analysis`, `run_key` and `trading_day`. Claude reads the
standing guide, the numbers and the earlier analyses, saves one analysis per subject and
submits the run, all through the application, with the nightly key (`NIGHTLY_API_KEY`): it
cannot change who gets the email. The whole run, step by step, is in
[`ANALYSIS_RUN.md`](ANALYSIS_RUN.md). Where a run stands:

```bash
uv run python -m claude app run "RUN_KEY"                     # subjects, saved, missing
uv run python -m stock_analysis.pipeline check-analysis RUN_KEY # exit 0 submitted, 3 not yet, 4 failed
```

`out_analysis_run` keeps when Claude was started (`fired_at`) and the session's address
(`session_url`), so a run that ran out of time can be opened and read.

## Where it runs

Developed and tested locally in Docker; production on Azure (decided 2026-11-19,
[`DECISIONS.md`](DECISIONS.md)). Only the parts that must always run are on the VM.

| Part | Production | Cost |
|---|---|---|
| Scheduler (LocalExecutor, 4 task slots), DAG processor, triggerer, `api-server --apps execution` (the API tasks report to) | A free **B2ats v2** Linux VM `airflow-vm` (2 vCPU, 1 GiB; 750 free hours a month), in Docker, in **Spain Central**: the subscription may deploy only in five regions, and only Spain Central offers it this size (outside zone 1) | $0 |
| The UI and REST API: `api-server --apps core` | A **Container App that scales to zero**, open only to your IP | about $0 |
| Airflow's own database | An `airflow` database on `stock-db-bk`, with small connection pools (the server allows 50 connections in all) | $0 |
| Task logs | Blob storage (Airflow's remote logging), so the UI can read what the VM wrote | cents |
| The work | The existing Container Apps Jobs `stock-ingest` and `stock-quotes`, started by Airflow | per second, mostly inside the free allowance |
| Starting the jobs | The VM's managed identity, allowed to start only those two jobs | — |

The image (`orchestration/Dockerfile`) is the official `apache/airflow:3.4.0-python3.12` with
the DAGs, the plugin `stock_orch` and `stock_analysis.pipeline` copied in. It doesn't need
the project's own dependencies: those stay in the jobs' image.

## Running it locally

From the repository root, with Docker Desktop running. The compose file has the same layout
as Azure, plus a local metadata PostgreSQL:

```bash
docker compose -f orchestration/compose.yaml up -d --build --wait   # UI at http://127.0.0.1:8080
docker compose -f orchestration/compose.yaml exec airflow-scheduler airflow dags list-import-errors
docker compose -f orchestration/compose.yaml down                   # stop; the history stays
```

- `.env` settings:
  - `AIRFLOW__API_AUTH__JWT_SECRET` (any long random text);
  - `STOCK_WRITER_DB_PASSWORD`, or `STOCK_PIPELINE_DB_URL` for another database;
  - `BREVO_API_KEY`, `WATCHLIST_EMAIL_FROM` and `PIPELINE_ALERT_TO` for the alert;
  - `GITHUB_DISPATCH_TOKEN`: a fine-grained token for this repository with "Actions: write";
  - `AZURE_SUBSCRIPTION_ID`.
- Starting the real Azure jobs from the PC needs a short-lived token:
  `AZURE_ARM_TOKEN=$(az account get-access-token --query accessToken -o tsv)`, given to
  `docker compose up`. On the VM the managed identity replaces it.
- Every check also runs by hand: `uv run python -m stock_analysis.pipeline check-prices
  RUN_KEY` (after `start RUN_KEY`).

## When Azure or GitHub doesn't answer

Airflow starts each job run and asks for its status through Azure's control service
(`management.azure.com`). A call without an answer says nothing about the run: on 24 Nov 2026
one status call timed out, the task failed, and the night stopped although the download
itself succeeded. So (`orchestration/plugins/stock_orch/azure_jobs.py`):

- an unanswered status call is asked again at the next poll, until the task's own time limit;
- an unanswered start is tried again for about ten minutes, each time first looking for a run
  that Azure started without its answer arriving;
- a retry of the task waits for a run with the same arguments that is still going;
- a refusal (no permission, wrong address) still fails: a start at once, the wait after 10
  polls in a row. A run that Azure reports as failed fails the task, as before.

`wait_for_analysis` likewise asks the database again at its next poll; 12 unanswered polls
in a row fail it. `start_claude` is retried (3 times, waiting longer each time) when the
routine's service is busy or doesn't answer.

## Rerunning a failed night

A failed run stays failed in `ops_pipeline_run` whatever later steps do, except the last
task, `finish`: Airflow runs it only once every branch succeeded, so it marks the night ok.
Once the cause is fixed, clear the night's failed tasks and those after them, and Airflow
reruns just those (here 19 to 23 Nov 2026, through Azure's run-command):

```bash
az vm run-command invoke -g stock-rg -n airflow-vm --command-id RunShellScript --scripts \
  "docker exec airflow-scheduler-1 airflow tasks clear stock_nightly \
   -s 2026-11-19T00:00:00+00:00 -e 2026-11-24T00:00:00+00:00 --only-failed --downstream --yes"
```

Clearing `start_claude` with the tasks after it gives the run a new Claude session when the
last one ran out of time; a run already submitted is not started again, so clearing from
`render` on only rebuilds the reports. The audit (`pipeline-watch.yml`,
also started by hand with `gh workflow run pipeline-watch.yml`) reads the run log.

## Checks

- `tests/test_pipeline.py` (the usual `uv run pytest`): trading days, every check against the
  local test database, GitHub and Brevo mocked with `respx`, and a test that the module
  imports without pandas or SQLAlchemy.
- `orchestration/tests/` runs in the Airflow image: the job operator and its trigger, the
  analysis trigger, the evening trigger, the UI's firewall rule, and both DAGs' task order.
- Claude's steps (`tests/test_pipeline.py`): opening a run, the routine call (its headers and
  payload, no second session, a new one after the time ran out, retry on a busy service, a
  refusal), the wait, the report check, taking requests, the request audit, holidays.
- The DAGs run end to end with every outside call stubbed (`dag.test()` in the Airflow image,
  2026-12-12): a trading night, a night after a holiday (the analysis skipped, the night
  `ok`), a request with and without `recompute`, no request (the run stops), and a failed
  report check (`finish` not reached).

  ```bash
  docker compose -f orchestration/compose.yaml run --rm --no-deps --entrypoint bash airflow-scheduler \
      -c "pip install -q pytest respx && cd /opt/stock/orchestration/plugins && \
          python -m pytest -q -p no:cacheprovider /opt/stock/orchestration/tests"
  ```
- Checked against Azure from local Airflow (2026-11-19):
  - a `stock_quotes` run started by Airflow ran on Azure and stored 514 quotes on the server;
  - two `stock-ingest` runs started at the same time both succeeded, so the parallel
    quality, coverage and nightly steps work.

## Memory on the VM

Measured at rest in this layout (2026-11-19): scheduler 261 MiB, execution API 251 MiB,
triggerer 224 MiB, DAG processor 194 MiB, about 930 MiB together. Ubuntu needs about 200 MiB
more, so the free 1 GiB VM gets a 3 GiB swap file at first boot
(`deploy/airflow/cloud-init.yaml`). The execution API and the triggerer sit idle most of the
day and can swap out. If the VM is slow or a process is killed for memory, resize it to B1ms
(2 GiB, about $18 a month), with nothing to reinstall: `az vm resize -g stock-rg -n airflow-vm
--size Standard_B1ms`.

## Going live

All after the merge to `main`, in this order. The jobs' cron and Airflow change hands in one
evening: never before (nothing would run) and never after (everything would run twice).

1. The workflows build `stock-analysis-ingest` (with `--no-nightly`, `--no-site` and the
   firewall rule per command) and `stock-airflow`. Make the `stock-airflow` package public
   (GitHub, Packages, its settings), as the ingest image is.
2. Add `GITHUB_DISPATCH_TOKEN` to `.env`: a fine-grained token for this repository with
   "Actions: write".
3. `powershell -ExecutionPolicy Bypass -File deploy\ingest-job.ps1`, then
   `deploy\quotes-job.ps1`: both jobs are recreated with trigger Manual (no schedule).
4. `powershell -ExecutionPolicy Bypass -File deploy\airflow.ps1`. It creates Airflow's
   database (and applies migration `011`), Blob logging, the UI app, and the VM with Airflow
   running, then unpauses both DAGs. To use a VM made on Azure's "Free account virtual
   machine" page instead, create it first as `airflow-vm`; the script then skips that step.
5. Open the UI (the script prints its address), trigger `stock_quotes` once, and watch the
   first night.
6. Turn the audit on: `gh variable set PIPELINE_WATCH --body on`. It checks from the next
   3-hour slot on.

Issue #60 added Claude's analysis and the report job to the night; its own switch is in
[`ANALYSIS_RUN.md`](ANALYSIS_RUN.md), "The switch".

## Not done yet

Follow-ups (a separate issue): housekeeping (`airflow db clean`, log retention), warnings
before credentials expire, manual DAGs for `db reparse`, and the bulk SEC files. A stricter
hourly check (the quotes must come from the current US session) is optional.
