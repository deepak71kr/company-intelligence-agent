"""Database connection, duplicate-safe company records and the run lock."""

import time

from sqlalchemy import Engine, create_engine, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.identity import aliases_for, clean_name
from app.models import Alias, Base, Company, Run, RunLock, now

LOCK_ID = 1


def make_engine(url: str) -> Engine:
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url.removeprefix(prefix)
    # pre_ping replaces connections that Neon closed while it was idle
    return create_engine(url, pool_pre_ping=True)


def create_tables(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        if session.get(RunLock, LOCK_ID) is None:
            session.add(RunLock(id=LOCK_ID, expires_at=0))
            try:
                session.commit()
            except IntegrityError:  # another copy of the app created it first
                session.rollback()


def find_company(session: Session, name: str, website: str | None) -> Company | None:
    keys = aliases_for(name, website)
    return session.scalar(select(Company).join(Alias).where(Alias.key.in_(keys)))


def get_or_create_company(
    session: Session, name: str, website: str | None, found_website: str | None = None
) -> Company:
    """Return the one record for this company, creating it if needed.

    `website` comes from the Sheet. `found_website` is one we looked up ourselves,
    so the row's name must also lead back to the same record next time.
    """
    company = find_company(session, name, website or found_website)
    try:
        if company is None:
            company = Company(name=name, website=website or found_website)
            company.aliases = [Alias(key=key) for key in aliases_for(name, company.website)]
            session.add(company)
            session.flush()
        name_key = f"name:{clean_name(name)}"
        if not website and session.get(Alias, name_key) is None:
            session.add(Alias(key=name_key, company_id=company.id))
        session.commit()
    except IntegrityError:  # someone else saved the same company at the same moment
        session.rollback()
        company = find_company(session, name, website or found_website)
        if company is None:
            raise
    return company


def start_run(session: Session, trigger: str, lock_seconds: float) -> Run | None:
    """Create a run and take the lock. None if another run still holds it."""
    current = time.time()
    run = Run(trigger=trigger)
    session.add(run)
    session.flush()
    taken = session.execute(
        update(RunLock)
        .where(RunLock.id == LOCK_ID, RunLock.expires_at < current)
        .values(run_id=run.id, expires_at=current + lock_seconds)
    )
    if taken.rowcount != 1:
        session.rollback()
        return None
    session.commit()
    return run


def extend_lock(session: Session, run_id: int, lock_seconds: float) -> bool:
    """Keep the lock while working. False means it expired and another run took over."""
    kept = session.execute(
        update(RunLock)
        .where(RunLock.id == LOCK_ID, RunLock.run_id == run_id)
        .values(expires_at=time.time() + lock_seconds)
    )
    session.commit()
    return kept.rowcount == 1


def finish_run(session: Session, run: Run, counts: dict, error: str | None = None) -> None:
    run.status = "failed" if error else "finished"
    run.counts, run.error, run.finished_at = counts, error, now()
    session.execute(
        update(RunLock)
        .where(RunLock.id == LOCK_ID, RunLock.run_id == run.id)
        .values(run_id=None, expires_at=0)
    )
    session.commit()
