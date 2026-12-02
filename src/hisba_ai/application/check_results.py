"""Saving every finished check (audit trail, operator review queue, evals on real traffic).

Saving is best-effort: the user asked whether a promotion is honest, and a failed or slow save
must never turn that answer into an error. ``CheckRecorder`` therefore swallows every failure
(logged) and bounds the wait with a timeout.
"""

import asyncio
import logging
from typing import Protocol

from hisba_ai.application.report import CheckReport

logger = logging.getLogger(__name__)


class CheckResultSink(Protocol):
    """Stores one finished check. May raise; the recorder handles it."""

    async def save(self, report: CheckReport) -> None: ...


class DiscardCheckResults:
    """Used when saving is switched off (``results.enabled = false``)."""

    async def save(self, report: CheckReport) -> None:
        return None


class CheckRecorder:
    def __init__(self, sink: CheckResultSink, *, timeout_seconds: float) -> None:
        self._sink = sink
        self._timeout = timeout_seconds

    async def record(self, report: CheckReport) -> None:
        try:
            await asyncio.wait_for(self._sink.save(report), timeout=self._timeout)
        except Exception:  # best-effort by design: any failure is logged, never raised
            logger.warning(
                "check result not saved id=%s verdict=%s", report.id, report.verdict, exc_info=True
            )
