"""One run: read the Sheet, research and judge new companies, write the verdicts back."""

import asyncio
import logging
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from app.db import extend_lock, find_company, finish_run, get_or_create_company
from app.identity import domain_of
from app.judge import CHECKS, Decision, Judge, JudgeUnavailable, SignalText
from app.models import Company, Run, Signal, Verdict, now
from app.research import Research
from app.sheet import CompanySheet, SheetRow

logger = logging.getLogger(__name__)

LOCK_SECONDS = 8 * 60  # longer than one company can take
RUN_SECONDS = 8 * 60  # stay well inside the host's 15 idle minutes
MAX_ATTEMPTS = 3
SIGNALS_STAY_FRESH = timedelta(hours=24)

Key = tuple[str, str]


def describe(verdict: Verdict) -> dict[str, str]:
    """The cells a person sees in the Sheet."""
    lines = []
    for check in verdict.checks:
        label = CHECKS[check["name"]].split(":")[0]
        if check["score"] is None:
            lines.append(f"• {label}: unknown")
        else:
            quote = check["evidence"][0]
            lines.append(f"• {label} {check['score']}/2: “{quote['quote']}” [{quote['source']}]")
    return {
        "Status": "Done",
        "Fit": verdict.fit,
        "Confidence": f"{verdict.confidence}%",
        "Evidence": f"{verdict.reasoning}\n\n" + "\n".join(lines),
        "Follow-up question": verdict.follow_up_question,
        "Updated at": f"{verdict.created_at:%d %b %Y %H:%M} UTC",
    }


def message(status: str) -> dict[str, str]:
    """A status, with old results cleared so they can't be mistaken for this company's."""
    return {
        "Status": status, "Fit": "", "Confidence": "", "Evidence": "", "Follow-up question": "",
        "Updated at": "",
    }  # fmt: skip


class Pipeline:
    def __init__(
        self,
        engine: Engine,
        sheet: CompanySheet,
        judge: Judge,
        research: Callable[[str, str | None], Awaitable[Research]],
    ):
        self._engine, self._sheet, self._judge, self._research = engine, sheet, judge, research

    async def run(self, run_id: int) -> None:
        """Always closes the run and frees the lock, whatever goes wrong."""
        counts, error = Counter(), None
        try:
            await self._work(run_id, counts)
        except Exception as problem:
            logger.exception("Run %s failed", run_id)
            error = type(problem).__name__
        await asyncio.to_thread(self._finish, run_id, dict(counts), error)

    async def _work(self, run_id: int, counts: Counter) -> None:
        deadline = time.monotonic() + RUN_SECONDS
        tried: set[Key] = set()
        notes: dict[Key, dict[str, str]] = {}
        while True:
            # Read again before each company, so rows added during a run are included.
            rows = await asyncio.to_thread(self._sheet.read)
            for key in await asyncio.to_thread(self._reset_requested, rows):
                tried.discard(key)
                notes[key] = message("Queued")
            finished, due = await asyncio.to_thread(self._sort, rows)
            row = next((r for r in due if (r.company, r.website) not in tried), None)
            stop = row is None or time.monotonic() > deadline
            if not stop:
                notes[(row.company, row.website)] = message("Researching…")
            await asyncio.to_thread(self._sheet.sync, notes | finished)
            if stop:
                return
            if not await asyncio.to_thread(self._keep_lock, run_id):
                logger.warning("Run %s lost its lock and stopped", run_id)
                return

            key = (row.company, row.website)
            tried.add(key)
            try:
                await self._process(row)
                counts["judged"] += 1
            except JudgeUnavailable:
                # Signals are saved, so the next run goes straight to judging.
                counts["waiting"] += 1
                notes[key] = message("Waiting for the AI service; will retry")
            except Exception as problem:  # one bad company must not stop the others
                logger.exception("Company in row %s failed", row.number)
                counts["failed"] += 1
                await asyncio.to_thread(self._record_failure, row, type(problem).__name__)
                notes[key] = message("Problem; will retry")

    def _reset_requested(self, rows: list[SheetRow]) -> list[Key]:
        """Typing "refresh" in a Status cell asks for that company to be researched again."""
        keys = []
        with Session(self._engine) as session:
            for row in rows:
                if row.outputs["Status"].casefold() != "refresh":
                    continue
                keys.append((row.company, row.website))
                if company := find_company(session, row.company, row.website):
                    session.execute(delete(Signal).where(Signal.company_id == company.id))
                    company.status, company.attempts = "pending", 0
            session.commit()
        return keys

    def _sort(self, rows: list[SheetRow]) -> tuple[dict[Key, dict[str, str]], list[SheetRow]]:
        """Split rows into those with a final answer and those still needing work."""
        finished, due = {}, []
        with Session(self._engine) as session:
            for row in rows:
                company = find_company(session, row.company, row.website)
                if company and company.status == "done":
                    finished[(row.company, row.website)] = describe(company.verdict)
                elif company and company.status == "failed":
                    finished[(row.company, row.website)] = message(
                        f"Failed after {MAX_ATTEMPTS} tries ({company.last_error})"
                    )
                else:
                    due.append(row)
        return finished, due

    async def _process(self, row: SheetRow) -> None:
        website = row.website if domain_of(row.website) else None
        company_id, signals = await asyncio.to_thread(self._saved_signals, row)
        if signals is None:
            found = await self._research(row.company, website)
            company_id, signals = await asyncio.to_thread(self._save_signals, row, website, found)
        if signals is None:  # the website we found belongs to a company already judged
            return
        decision = await self._judge.judge(row.company, signals)
        await asyncio.to_thread(self._save_verdict, company_id, decision)

    def _saved_signals(self, row: SheetRow) -> tuple[int | None, list[SignalText] | None]:
        """Reuse recent research when only the judging failed last time."""
        with Session(self._engine) as session:
            company = find_company(session, row.company, row.website)
            if company is None or not company.signals:
                return None, None
            collected = company.signals[0].collected_at
            if collected.tzinfo is None:  # SQLite drops the timezone
                collected = collected.replace(tzinfo=UTC)
            if datetime.now(UTC) - collected > SIGNALS_STAY_FRESH:
                return None, None
            return company.id, self._texts(company)

    def _save_signals(
        self, row: SheetRow, website: str | None, found: Research
    ) -> tuple[int, list[SignalText] | None]:
        with Session(self._engine) as session:
            company = get_or_create_company(session, row.company, website, found.website)
            if company.status == "done":
                return company.id, None
            session.execute(delete(Signal).where(Signal.company_id == company.id))
            session.add_all(
                Signal(company_id=company.id, **vars(finding)) for finding in found.findings
            )
            session.commit()
            session.refresh(company)
            return company.id, self._texts(company)

    @staticmethod
    def _texts(company: Company) -> list[SignalText]:
        return [SignalText(f"S{s.id}", s.source, s.url, s.content) for s in company.signals if s.ok]

    def _save_verdict(self, company_id: int, decision: Decision) -> None:
        with Session(self._engine) as session:
            session.execute(delete(Verdict).where(Verdict.company_id == company_id))
            session.add(Verdict(company_id=company_id, **vars(decision)))
            company = session.get(Company, company_id)
            company.status, company.last_error = "done", None
            session.commit()

    def _record_failure(self, row: SheetRow, reason: str) -> None:
        website = row.website if domain_of(row.website) else None
        with Session(self._engine) as session:
            company = get_or_create_company(session, row.company, website)
            company.attempts += 1
            company.last_error = reason
            if company.attempts >= MAX_ATTEMPTS:
                company.status = "failed"
            session.commit()

    def _keep_lock(self, run_id: int) -> bool:
        with Session(self._engine) as session:
            return extend_lock(session, run_id, LOCK_SECONDS)

    def _finish(self, run_id: int, counts: dict, error: str | None) -> None:
        with Session(self._engine) as session:
            finish_run(session, session.get(Run, run_id), counts, error)


def close_interrupted_runs(session: Session, current_run_id: int) -> None:
    """Runs cut off by a restart would otherwise look like they're still going."""
    for run in session.scalars(select(Run).where(Run.status == "running", Run.id < current_run_id)):
        run.status, run.finished_at = "interrupted", now()
    session.commit()
