"""Wait in the triggerer for Claude to submit its analysis run (issue #60).

Airflow started the Claude routine (runlog.start_claude); Claude saves each subject's analysis
and submits the run through the application. The check is stock_analysis.pipeline.
check_analysis, called every `poll_seconds` until Claude submitted or `wait_hours`
(config/pipeline.toml [analysis]) have passed since Claude was started. A database that
doesn't answer is asked again at the next poll; only FAILED_CALLS polls in a row fail it."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from airflow.sdk import BaseOperator
from airflow.sdk.exceptions import AirflowFailException
from airflow.triggers.base import BaseTrigger, TriggerEvent

from stock_analysis import pipeline as p

FAILED_CALLS = 12  # polls in a row without an answer before the wait fails

log = logging.getLogger(__name__)


def check(run_key: str) -> p.Result:
    with p.connect() as conn:
        return p.check_analysis(conn, run_key, p.utcnow(), p.load_config())


class AnalysisTrigger(BaseTrigger):
    def __init__(self, run_key: str, poll_seconds: float = 300.0):
        super().__init__()
        self.run_key, self.poll_seconds = run_key, poll_seconds

    def serialize(self) -> tuple[str, dict[str, Any]]:
        return (
            "stock_orch.analysis.AnalysisTrigger",
            {"run_key": self.run_key, "poll_seconds": self.poll_seconds},
        )

    async def run(self):
        failed = 0
        while True:
            try:
                result = await asyncio.to_thread(check, self.run_key)
                failed = 0
            except Exception as exc:  # noqa: BLE001 - the database didn't answer this time
                failed += 1
                log.warning("The database did not answer (%s): asking again", exc)
                code = p.FAILED if failed >= FAILED_CALLS else p.NOT_YET
                message = f"The database did not answer {failed} times in a row: {exc}"
                result = p.Result(code, message, {})
            if result.code != p.NOT_YET:
                yield TriggerEvent(
                    {"code": result.code, "message": result.message, "detail": result.detail}
                )
                return
            log.info("%s", result.message)
            await asyncio.sleep(self.poll_seconds)


class WaitForAnalysisOperator(BaseOperator):
    """Deferred until Claude submitted the run, or its time ran out."""

    template_fields = ("run_key",)
    ui_color = "#e8dcf5"

    def __init__(self, *, run_key: str, poll_seconds: float | None = None, **kwargs):
        super().__init__(**kwargs)
        self.run_key, self.poll_seconds = run_key, poll_seconds

    def execute(self, context):
        poll = self.poll_seconds
        if poll is None:
            poll = p.load_config()["analysis"]["poll_minutes"] * 60.0
        self.defer(trigger=AnalysisTrigger(self.run_key, poll), method_name="execute_complete")

    def execute_complete(self, context, event: dict):
        from stock_orch import runlog

        result = p.Result(event["code"], event["message"], event.get("detail") or {})
        runlog.record(self.run_key, self.task_id, result)
        if result.code != p.DONE:
            raise AirflowFailException(result.message)
        return result.message
