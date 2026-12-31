"""Database connection, duplicate-safe company records and the run lock."""

import time

from sqlalchemy import Engine, create_engine, delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.identity import aliases_for, clean_name
from app.models import Alias, Base, Company, Run, RunLock, Signal, Verdict, now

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


def _merge(session: Session, old: Company, kept: Company) -> None:
    """Two records turned out to be one company: point every name at the one we keep."""
    session.execute(update(Alias).where(Alias.company_id == old.id).values(company_id=kept.id))
    for table in (Signal, Verdict):
        session.execute(delete(table).where(table.company_id == old.id))
    session.execute(delete(Company).where(Company.id == old.id))
    session.expire_all()


def _get_or_create(
    session: Session, name: str, website: str | None, found_website: str | None
) -> Company:
    company = find_company(session, name, website)
    if found_website and not website:
        same_site = find_company(session, name, found_website)
        if company and same_site and company.id != same_site.id:
            _merge(session, old=company, kept=same_site)
        company = same_site or company
    if company is None:
        company = Company(name=name)
        session.add(company)
        session.flush()
    company.website = company.website or website or found_website

    keys = aliases_for(name, website or found_website)
    if not website:  # the Sheet row has only a name, so the name must lead here next time
        keys.append(f"name:{clean_name(name)}")
    for key in dict.fromkeys(keys):
        if session.get(Alias, key) is None:
            session.add(Alias(key=key, company_id=company.id))
    session.commit()
    return company


def get_or_create_company(
    session: Session, name: str, website: str | None, found_website: str | None = None
) -> Company:
    """Return the one record for this company, creating it if needed.

    `website` comes from the Sheet. `found_website` is one we looked up ourselves, perhaps
    only on a later try, so an existing record may need to learn it.
    """
    try:
        return _get_or_create(session, name, website, found_website)
    except IntegrityError:  # someone else saved the same company at the same moment
        session.rollback()
        return _get_or_create(session, name, website, found_website)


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
