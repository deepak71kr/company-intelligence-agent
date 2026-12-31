"""Starts runs and answers questions about them."""

import asyncio
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.db import create_tables, make_engine, start_run
from app.judge import build_judge
from app.models import Company, Run, RunLock
from app.pipeline import LOCK_SECONDS, Pipeline, close_interrupted_runs
from app.research import research
from app.sheet import CompanySheet, open_worksheet

COOLDOWN_SECONDS = 10


class NotConfigured(Exception):
    pass


class TooSoon(Exception):
    pass


def missing_settings(settings: Settings) -> list[str]:
    needed = ["database_url", "google_service_account_json", "sheet_id", "pipeline_token"]
    missing = [name.upper() for name in needed if not getattr(settings, name)]
    if not (settings.gemini_api_key or settings.groq_api_key):
        missing.append("GEMINI_API_KEY or GROQ_API_KEY")
    return missing


def read_service_account(value: str) -> str:
    """Accept the key file's content, or its path when running locally."""
    value = value.strip().strip("'\"").strip()
    try:
        text = value if value.startswith("{") else Path(value).read_text(encoding="utf-8")
        if json.loads(text)["type"] == "service_account":
            return text
    except (OSError, ValueError, KeyError, TypeError):
        pass
    raise NotConfigured(
        "GOOGLE_SERVICE_ACCOUNT_JSON must be the whole content of the key file, from { to }. "
        "On a server, a path on your own computer doesn't work."
    )


def build_service(settings: Settings) -> "Service":
    if missing := missing_settings(settings):
        raise NotConfigured(f"Missing settings: {', '.join(missing)}")
    # Checked first, because it's the easiest one to get wrong
    account = read_service_account(settings.google_service_account_json.get_secret_value())
    engine = make_engine(settings.database_url.get_secret_value())
    create_tables(engine)
    link = re.search(r"/d/([\w-]+)", settings.sheet_id)  # accept the whole Sheet link too
    sheet = CompanySheet(open_worksheet(account, link.group(1) if link else settings.sheet_id))

    async def look_up(name: str, website: str | None):
        token = settings.github_token and settings.github_token.get_secret_value()
        return await research(
            name, website, settings.browser_timeout_seconds, token, settings.contact_url
        )

    return Service(engine, Pipeline(engine, sheet, build_judge(settings), look_up))


def _iso(moment: datetime | None) -> str | None:
    if moment and moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.isoformat() if moment else None


class Service:
    def __init__(self, engine: Engine, pipeline: Pipeline):
        self._engine, self._pipeline = engine, pipeline
        self._tasks: set[asyncio.Task] = set()

    async def start(self, trigger: str, trusted: bool) -> dict:
        run_id, is_new = await asyncio.to_thread(self._claim, trigger, trusted)
        if is_new:
            task = asyncio.create_task(self._pipeline.run(run_id))
            self._tasks.add(task)  # keep a reference, or Python may discard the task
            task.add_done_callback(self._tasks.discard)
        return {"run_id": run_id, "status": "started" if is_new else "already running"}

    def _claim(self, trigger: str, trusted: bool) -> tuple[int, bool]:
        with Session(self._engine) as session:
            last = session.scalar(select(Run).order_by(Run.id.desc()).limit(1))
            if last and last.finished_at and not trusted:
                finished = last.finished_at
                if finished.tzinfo is None:
                    finished = finished.replace(tzinfo=UTC)
                if (datetime.now(UTC) - finished).total_seconds() < COOLDOWN_SECONDS:
                    raise TooSoon
            run = start_run(session, trigger, LOCK_SECONDS)
            if run is None:
                return session.scalar(select(RunLock.run_id)) or (last.id if last else 0), False
            run_id = run.id
            close_interrupted_runs(session, run_id)
            return run_id, True

    def get_run(self, run_id: int) -> dict | None:
        with Session(self._engine) as session:
            run = session.get(Run, run_id)
            return run and {
                "id": run.id,
                "trigger": run.trigger,
                "status": run.status,
                "counts": run.counts,
                "error": run.error,
                "started_at": _iso(run.started_at),
                "finished_at": _iso(run.finished_at),
            }

    def list_companies(self) -> list[dict]:
        with Session(self._engine) as session:
            query = (
                select(Company).options(selectinload(Company.verdict)).order_by(Company.id.desc())
            )
            return [self._company(company) for company in session.scalars(query.limit(200))]

    def get_company(self, company_id: int) -> dict | None:
        with Session(self._engine) as session:
            company = session.get(Company, company_id)
            if company is None:
                return None
            signals = [
                {
                    "id": f"S{s.id}",
                    "source": s.source,
                    "ok": s.ok,
                    "url": s.url,
                    "content": s.content,
                    "error": s.error,
                    "collected_at": _iso(s.collected_at),
                }
                for s in company.signals
            ]
            return self._company(company) | {"signals": signals}

    @staticmethod
    def _company(company: Company) -> dict:
        v = company.verdict
        return {
            "id": company.id,
            "name": company.name,
            "website": company.website,
            "status": company.status,
            "verdict": v
            and {
                "fit": v.fit,
                "confidence": v.confidence,
                "checks": v.checks,
                "reasoning": v.reasoning,
                "follow_up_question": v.follow_up_question,
                "model": v.model,
                "created_at": _iso(v.created_at),
            },
        }
