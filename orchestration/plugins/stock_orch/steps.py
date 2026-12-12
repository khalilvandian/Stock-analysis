"""Steps both DAGs build (issues #30, #60): a run of an Azure job, and Claude's analysis
with everything after it.

    start_claude → wait_for_analysis → render → validate → email → check_report
        → publish_reports

- start_claude: opens the analysis run (out_analysis_run) and starts the Claude routine,
  which works only through the application and submits the run.
- wait_for_analysis: in the triggerer, until Claude submitted (or `wait_hours` passed).
- render, validate, email: runs of the job `stock-report` (python -m stock_analysis.report):
  the PDFs into Blob storage, their checks (a FAIL fails), one email per person.
- check_report: every report made and nothing failed behind them; the email has gone out
  with any failures listed, and this step sends Babak the alert.
- publish_reports: the Pages workflow, which reads the new analyses and PDFs.
"""

from __future__ import annotations

from datetime import timedelta

from airflow.sdk import task

from stock_orch import runlog
from stock_orch.analysis import WaitForAnalysisOperator
from stock_orch.azure_jobs import ContainerAppJobOperator

INGEST_JOB = "stock-ingest"  # one image, one job: each step is a run with its own command
REPORT_JOB = "stock-report"


def job_step(task_id: str, args: list[str], hours: float, key: str, job: str = INGEST_JOB,
             retries: int = 1) -> ContainerAppJobOperator:  # fmt: skip
    return ContainerAppJobOperator(
        task_id=task_id,
        job=job,
        args=args,
        run_key=key,
        execution_timeout=timedelta(hours=hours),
        retries=retries,
    )


def analysis_steps(key: str, subjects=None, start_rule: str = "all_success"):
    """Build the chain in the current DAG; returns its first and last task. `subjects`: a
    list or an XCom (None: the whole watch list, the market and the summaries)."""

    @task(task_id="start_claude", retries=3, trigger_rule=start_rule)
    def start_claude(key: str, subjects) -> str:
        return runlog.start_claude(key, "start_claude", subjects)

    @task(task_id="check_report", retries=0)
    def check_report(key: str) -> str:
        return runlog.check_report(key, "check_report")

    @task(task_id="publish_reports")
    def publish_reports(key: str) -> str:
        return runlog.publish_site(key, "publish_reports")

    first = start_claude(key, subjects)
    wait = WaitForAnalysisOperator(task_id="wait_for_analysis", run_key=key, retries=0)
    render = job_step("render", ["render", key], 1, key, job=REPORT_JOB)
    validate = job_step("validate", ["validate", key], 0.5, key, job=REPORT_JOB, retries=0)
    email = job_step("email", ["email", key], 0.5, key, job=REPORT_JOB)
    last = publish_reports(key)
    first >> wait >> render >> validate >> email >> check_report(key) >> last
    return first, last
