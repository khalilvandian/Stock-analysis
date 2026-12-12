"""stock_nightly: the weekday night after the US close (issues #30, #60, docs/ORCHESTRATION.md).

Airflow runs every piece as a task; the Azure jobs and the Claude routine have no schedule of
their own. Each heavy step is its own run of the job `stock-ingest`, so a failure reruns only
that step.

    start → fetch → check_fetch → build → check_build, then in parallel:
        quality                                                            ─┐
        coverage ─────────────────────┐                                     │
        nightly → check_nightly ──────┴→ publish_site                       ├→ finish
                        └──────────┐                                        │
        check_prices → mark_ready  ├→ session_day → start_claude → ...      │
                  └────────────────┘      ... → publish_reports            ─┘

- fetch: `db ingest --no-build --no-site`: the sources into the raw layer (ops_run).
- build: `db build`: the core layer from what changed (core_build).
- quality: `db check`: the database's own checks; a FAIL fails the task.
- coverage: `db coverage`: the day's coverage snapshot, shown on the site's Data page.
- nightly: `db nightly`: the screener, the watch list's numbers and the market numbers, which
  Claude reads.
- check_*: SQL on what the step stored (stock_analysis.pipeline), recorded in
  ops_pipeline_step; a failed check fails at once (no retry).
- mark_ready: the run's status `ready` (the data is checked).
- session_day: skips Claude's analysis after an NYSE holiday (no session to analyse); the
  steps after it are skipped and the night still finishes ok.
- start_claude ... publish_reports: Claude's analysis and its reports (stock_orch.steps).
- publish_site: the Pages workflow, once the coverage and the nightly numbers are stored.

A failure (a job run that failed after its retries, a failed check, a wait that ran out)
marks the run failed and emails the alert address.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from airflow.sdk import dag, task
from airflow.timetables.trigger import CronTriggerTimetable
from stock_orch import runlog
from stock_orch.steps import analysis_steps, job_step

KEY = "{{ run_id }}"  # Airflow's run id: the run log's run_key

DEFAULTS = {
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "on_failure_callback": runlog.on_failure,
}


@dag(
    dag_id="stock_nightly",
    description="Weekday night: fetch, build, checks, nightly numbers, Claude's analysis, reports",
    schedule=CronTriggerTimetable("30 22 * * 1-5", timezone="UTC"),
    start_date=datetime(2026, 11, 19),
    catchup=False,
    max_active_runs=1,
    dagrun_timeout=timedelta(hours=14),
    default_args=DEFAULTS,
    tags=["stock", "issue-30", "issue-60"],
    doc_md=__doc__,
)
def stock_nightly():
    @task
    def start(key: str) -> str:
        return runlog.begin(key, "stock_nightly")

    @task(retries=0)
    def check_fetch(key: str) -> str:
        return runlog.check(key, "check_fetch", "ingest")

    @task(retries=0)
    def check_build(key: str) -> str:
        return runlog.check(key, "check_build", "build")

    @task(retries=0)
    def check_prices(key: str) -> str:
        return runlog.check(key, "check_prices", "prices")

    @task(retries=0)
    def check_nightly(key: str) -> str:
        return runlog.check(key, "check_nightly", "nightly")

    @task
    def mark_ready(key: str) -> str:
        return runlog.set_status(key, "mark_ready", "ready", "Data ready for the session")

    @task
    def publish_site(key: str) -> str:
        return runlog.publish_site(key, "publish_site")

    @task.short_circuit(ignore_downstream_trigger_rules=False)
    def session_day(key: str) -> bool:
        return runlog.session_day(key)

    @task(trigger_rule="none_failed")  # a skipped analysis (a holiday) still finishes ok
    def finish(key: str) -> str:
        return runlog.set_status(key, "finish", "ok", "Run finished ok", closing=True)

    fetch = job_step("fetch", ["ingest", "--no-build", "--no-site"], 3, KEY)
    build = job_step("build", ["build"], 1.5, KEY)
    quality = job_step("quality", ["check"], 0.5, KEY)
    coverage = job_step("coverage", ["coverage"], 0.5, KEY)
    nightly = job_step("nightly", ["nightly"], 1, KEY)

    built = check_build(KEY)
    numbers = check_nightly(KEY)
    ready = mark_ready(KEY)
    site = publish_site(KEY)
    day = session_day(KEY)
    claude, reports = analysis_steps(KEY)
    done = finish(KEY)

    start(KEY) >> fetch >> check_fetch(KEY) >> build >> built
    built >> [quality, coverage, nightly]
    nightly >> numbers >> site
    coverage >> site
    built >> check_prices(KEY) >> ready
    [ready, numbers] >> day >> claude
    [quality, site, reports] >> done


stock_nightly()
