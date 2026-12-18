"""stock_analysis: an extra analysis run, asked for or started by hand (issue #60,
docs/ORCHESTRATION.md).

Every 15 minutes it takes the oldest run request not taken yet (ops_run_request, made with
`python -m claude app request ...` or POST /app/requests). Nothing waiting: the run stops at
once (skipped, nothing logged). Started by hand ("Trigger DAG" in the UI), it makes its own
request from the trigger's settings: subjects (empty: all), kind and reason.

    take_request → start → choose ─→ recompute → check_nightly ─┐
                              └──→ numbers_as_stored ────────────┴→ start_claude → ...
                                                                   ... → publish_reports → finish

- kind `recompute`: the nightly numbers again (`db nightly`) before Claude starts.
- kind `analysis`: Claude starts on the numbers stored.
- start_claude ... publish_reports: Claude's analysis and its reports (stock_orch.steps).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from airflow.providers.standard.operators.empty import EmptyOperator
from airflow.sdk import Param, dag, get_current_context, task
from airflow.timetables.trigger import CronTriggerTimetable
from stock_orch import runlog
from stock_orch.steps import analysis_steps, job_step

KEY = "{{ run_id }}"

DEFAULTS = {
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
    "retry_exponential_backoff": True,
    "on_failure_callback": runlog.on_failure,
}


@dag(
    dag_id="stock_analysis",
    description="An extra analysis: a run request, or started by hand",
    schedule=CronTriggerTimetable("*/15 * * * *", timezone="UTC"),
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,  # one at a time; the next request waits for the run before it
    dagrun_timeout=timedelta(hours=8),
    default_args=DEFAULTS,
    params={
        "subjects": Param([], type="array", description="market, symbols, summaries; empty: all"),
        "kind": Param("analysis", enum=["analysis", "recompute"]),
        "reason": Param("Started by hand in Airflow", type="string", minLength=3),
    },
    tags=["stock", "issue-60"],
    doc_md=__doc__,
)
def stock_analysis():
    @task.short_circuit  # nothing to do: every later task is skipped
    def take_request(key: str) -> dict | None:
        context = get_current_context()
        manual = None
        if context["dag_run"].run_type == "manual":
            manual = dict(context["params"])
        return runlog.take_request(key, manual)

    @task
    def start(key: str, request: dict) -> str:
        message = runlog.begin(key, "stock_analysis")
        return f"{message}: request {request['request_id']} by {request['by']}: {request['reason']}"

    @task.branch
    def choose(request: dict) -> str:
        return "recompute" if request["kind"] == "recompute" else "numbers_as_stored"

    @task(retries=0)
    def check_nightly(key: str) -> str:
        return runlog.check(key, "check_nightly", "nightly")

    @task
    def subjects(request: dict) -> list[str]:
        return request["subjects"]

    @task
    def finish(key: str) -> str:
        return runlog.set_status(key, "finish", "ok", "Run finished ok", closing=True)

    request = take_request(KEY)
    branch = choose(request)
    recompute = job_step("recompute", ["nightly"], 1, KEY)
    as_stored = EmptyOperator(task_id="numbers_as_stored")
    claude, reports = analysis_steps(
        KEY, subjects(request), start_rule="none_failed_min_one_success"
    )
    start(KEY, request) >> branch
    branch >> recompute >> check_nightly(KEY) >> claude
    branch >> as_stored >> claude
    reports >> finish(KEY)


stock_analysis()
