# Claude's analysis run

Issue #60. Every weekday night, once the night's data is checked, Airflow starts a Claude
session that writes the analysis of the market and of each watch-list stock. Claude only
interprets: every number is computed on the server first, and everything after the
analysis is done by Airflow. A night commits nothing to the repository. This page replaces
[`EVENING_RUN.md`](EVENING_RUN.md), the scheduled session that did all of it by hand until
December 2026.

```
stock_nightly (22:30 UTC)   fetch, build, checks, nightly numbers, check_prices
        │
        ▼
start_claude      opens the run (out_analysis_run) and fires the Claude routine
        │
Claude session    reads the guide, the numbers, earlier analyses; researches; saves one
        │         analysis per subject; submits         (only through the application)
        ▼
wait_for_analysis until the run is submitted (at most 4 hours)
        │
stock-report job  render → validate → email
        │
check_report, publish_reports (the site)
```

The tasks, their checks and their retries are in [`ORCHESTRATION.md`](ORCHESTRATION.md); the
operations Claude uses are in [`APPLICATION.md`](APPLICATION.md).

## 1. The numbers (before Claude starts)

The ingest job's `db nightly` computes and stores everything the analysis reads
(`stock_analysis.nightly`, [`INGEST.md`](INGEST.md)): the market screener's run
(`out_screener_*`), each watch-list stock's numbers (`out_stock_numbers`: its row of absolute
values, ratios, growth and DCF, its yearly history, prices, adjusted EPS, peers, next report)
and the market report's numbers (`out_market_numbers`). Airflow starts Claude only when
`check_nightly` found them all and `check_prices` found the last US close for at least 95% of
the S&P 500. After an NYSE holiday there is nothing new to analyse, and the analysis steps are
skipped.

## 2. The session

Airflow fires the routine "Watch list analysis (started by Airflow)" through its API
(`stock_analysis.pipeline.fire_claude`). The payload has three lines:

```
mode: analysis
run_key: scheduled__2026-12-14T22:30:00+00:00
trading_day: 2026-12-14
```

Each fire opens a **new** session with no memory of earlier runs. What earlier runs learned
is in the standing guide (`app guide`), which the session reads first. The routine's
instructions are short: check out `main` and follow
[`claude/instructions/nightly_analysis.md`](../claude/instructions/nightly_analysis.md).
In short, the session:

1. reads the guide, then `app run RUN_KEY` for the subjects still missing;
2. for each subject reads the stored numbers (absolute values and history before any ratio)
   and the last three analyses;
3. researches the session and the news since the previous analysis (dated, sourced);
4. writes every section fresh, or re-reads and confirms it, and saves it (`app save`). The
   application refuses an analysis with a missing section, an undated news item, an event
   that has passed described as coming, and so on, and lists every problem;
5. records EPS one-offs as corrections in the analysis (never in the stored figures);
6. updates the guide if it learned something lasting;
7. submits the run with a note on anything unusual (`app submit`).

It works with the nightly key, which opens the operations and nothing else: no general SQL,
no access to who gets the email. A start with `mode: check` (or no payload) is a connection
check that changes nothing.

## 3. The reports

When the run is submitted, Airflow runs the Azure Container Apps Job `stock-report` three
times (`python -m stock_analysis.report STEP RUN_KEY`; image `Dockerfile.report`, with
Chromium):

| Step | What it does |
|---|---|
| `render` | One PDF per stock, the market report and the watch-list summary, from the stored numbers and the run's analyses, into the private Blob container `stockreportsbk/reports` (`<SYMBOL\|market\|summaries>/YYYY-MM-DD_HHMM.pdf`, the time the run was submitted). Records each in `out_watchlist_run` / `out_market_run` and what was made in `out_analysis_run.report_json`. A subject that fails is named; the others are still made |
| `validate` | The run's checks (`stock_analysis.report.validate`): a PDF for every subject, entry price = target P/E × adjusted EPS (+ stakes), the screener's rules, the identities between absolute values, outliers. A FAIL fails the step |
| `email` | One email per person on the list (`user_report_recipient`), through Brevo, every PDF attached. Each person gets a run once (`out_report_email`), so a retry emails only those who haven't had it |

`check_report` then fails, and Babak gets an alert, when a report could not be made or a
check failed behind it. The email has already gone out, listing the problem. Last,
`publish_reports` starts the Pages workflow: the site reads the analyses and runs from the
database and copies the PDFs from Blob (https://khalilvandian.github.io/Stock-analysis/).

Each step can be repeated: rendering a run again gives the same file names and replaces its
PDFs and rows.

## Extra runs

An analysis outside the night, for some subjects or all:

```bash
uv run python -m claude app request analysis GOOGL --reason "results tonight"
uv run python -m claude app request recompute --reason "numbers changed after a fix"
```

The `stock_analysis` DAG takes the request within 15 minutes and runs the same chain
(`recompute` first runs `db nightly` again). It can also be started by hand in the Airflow
UI, with the subjects, the kind and the reason as settings.

## When something goes wrong

| What | What happens | What to do |
|---|---|---|
| The routine can't be reached, or is busy | `start_claude` retries (3 times); a refusal fails it at once | Check `CLAUDE_ROUTINE_URL` and `CLAUDE_ROUTINE_TOKEN` on the VM, and the routine at claude.ai |
| Claude doesn't submit within 4 hours | `wait_for_analysis` fails; the alert names the subjects missing and the session's address (`out_analysis_run.session_url`) | Open the session and read why. Clear `start_claude` and the tasks after it: a new session does only the missing subjects |
| An analysis is refused | The session reads the reasons, fixes the text and saves again | Nothing, unless it gives up; then as above |
| A report can't be made, or a check fails | The email goes out without it and names it; `check_report` sends the alert | Fix the cause, then clear `render` and the tasks after it |
| The email fails for one person | The others still get theirs; the step fails and names the person (address masked). After Brevo's refusal that person's mark is taken back; after no answer it stays, since the email may have gone out | Check the address (`app recipients`); clear `email`, which sends only to those without a mark |
| No session after a holiday | `session_day` skipped the analysis on purpose | Nothing |

Where a run stands (the two `pipeline` commands also record the check in the run log):

```bash
uv run python -m claude app run "RUN_KEY"                       # subjects, saved, missing
uv run python -m stock_analysis.pipeline check-analysis RUN_KEY # exit 0 submitted, 3 not yet, 4 failed
uv run python -m stock_analysis.pipeline check-report RUN_KEY   # exit 0 rendered and emailed
```

## Settings

| Setting | Where | What |
|---|---|---|
| `CLAUDE_ROUTINE_URL`, `CLAUDE_ROUTINE_TOKEN` | `.env` on the Airflow VM (`deploy/airflow.ps1` copies them from the local `.env`) | The routine's fire address and its token |
| `NIGHTLY_API_KEY` | App setting on `stock-api-bk`; the nightly routine's cloud environment sends it as the header `X-API-Key` | The session's key to the application |
| `[analysis]` in `config/pipeline.toml` | The repository | `wait_hours`, `poll_minutes`, `request_max_wait_hours` |
| `BREVO_API_KEY`, `WATCHLIST_EMAIL_FROM` | Secrets of the `stock-report` job (`deploy/report-job.ps1`) | The email |
| `STOCK_REPORTS_URL` | The `stock-report` job | The Blob container; the job signs in with its managed identity |

## The switch (December 2026)

Done once, when the pull request of issue #60 is merged. The old routine and the new code
can't run side by side: the old one commits notes to `main`, which no longer has its scripts.

1. Before the merge: the old routine's schedule is removed; the new routine's cloud
   environment sends the nightly key.
2. The merge deploys migration `016`, the web API and Airflow (`deploy.yml`) and builds the
   `stock-report` image (`report-image.yml`). From then on the night at 22:30 UTC starts
   Claude, so steps 3 to 5 are done the same day, before it.
3. Make the `stock-report` package public (GitHub, Packages), then
   `powershell -ExecutionPolicy Bypass -File deploy\report-job.ps1` (it also lets the Airflow
   VM start the job).
4. `powershell -ExecutionPolicy Bypass -File deploy\airflow.ps1 -SkipUi`: it adds
   `CLAUDE_ROUTINE_URL` and `CLAUDE_ROUTINE_TOKEN` to the VM's settings and unpauses
   `stock_analysis` (a new DAG starts paused).
5. `app recipient-add` for each person who gets the email.
6. The last notes of the old routine are imported as the first analyses, and its last PDFs are
   copied to Blob.
7. One extra run by hand (`stock_analysis`, all subjects) and a check of everything it made:
   the analyses, the PDFs, the email, the site, no commit.
