from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import create_tables, extend_lock, finish_run, get_or_create_company, start_run
from app.identity import clean_name, domain_of
from app.models import Company, Run, Signal


def count(session, model):
    return session.scalar(select(func.count()).select_from(model))


@pytest.mark.parametrize(
    ("website", "domain"),
    [
        ("https://www.Zomato.com/india?x=1", "zomato.com"),
        ("zomato.com", "zomato.com"),
        ("careers.zomato.com", "careers.zomato.com"),
        ("", None),
        ("not a site", None),
        ("ftp://zomato.com", None),
        ("http://[broken", None),
    ],
)
def test_domain_of(website, domain):
    assert domain_of(website) == domain


def test_clean_name():
    assert clean_name("  Zomato  Pvt. Ltd. ") == "zomato"
    assert clean_name("Limited") == "limited"


def test_same_company_is_saved_once(session):
    first = get_or_create_company(session, "Zomato", "https://www.zomato.com")
    again = get_or_create_company(session, "Zomato Ltd", "zomato.com/about")
    assert first.id == again.id
    assert count(session, Company) == 1


def test_found_website_links_name_and_domain(session):
    by_name = get_or_create_company(session, "Zomato", None, found_website="zomato.com")
    assert get_or_create_company(session, "zomato", None).id == by_name.id
    assert get_or_create_company(session, "Zomato", "https://zomato.com").id == by_name.id
    assert count(session, Company) == 1


def test_website_found_on_a_later_try_updates_the_same_record(session):
    first = get_or_create_company(session, "Zomato", None)
    later = get_or_create_company(session, "Zomato", None, found_website="https://zomato.com/")
    assert (later.id, later.website) == (first.id, "https://zomato.com/")
    assert get_or_create_company(session, "Zomato", "zomato.com").id == first.id
    assert count(session, Company) == 1


def test_records_that_turn_out_to_be_one_company_are_merged(session):
    by_name = get_or_create_company(session, "Zomato", None)
    session.add(Signal(company_id=by_name.id, source="news", ok=True))
    session.commit()
    by_site = get_or_create_company(session, "Zomato India", "zomato.com")
    merged = get_or_create_company(session, "Zomato", None, found_website="https://zomato.com/")
    assert merged.id == by_site.id
    assert get_or_create_company(session, "Zomato", None).id == by_site.id
    assert (count(session, Company), count(session, Signal)) == (1, 0)


def test_same_name_with_different_websites_stays_separate(session):
    first = get_or_create_company(session, "Apollo", "apollo.io")
    second = get_or_create_company(session, "Apollo", "apollohospitals.com")
    assert first.id != second.id


def test_only_one_run_at_a_time(session):
    run = start_run(session, "test", lock_seconds=60)
    assert start_run(session, "test", lock_seconds=60) is None
    assert count(session, Run) == 1
    finish_run(session, run, {"done": 1})
    assert start_run(session, "test", lock_seconds=60) is not None


def test_expired_lock_is_taken_over(session):
    crashed = start_run(session, "test", lock_seconds=-1)
    replacement = start_run(session, "test", lock_seconds=60)
    assert replacement is not None
    assert extend_lock(session, crashed.id, 60) is False
    finish_run(session, crashed, {})  # the old run must not free the new run's lock
    assert start_run(session, "test", lock_seconds=60) is None


def test_simultaneous_starts_give_one_run(engine):
    def attempt(_):
        with Session(engine) as session:
            return start_run(session, "test", lock_seconds=60) is not None

    with ThreadPoolExecutor(4) as pool:
        assert sum(pool.map(attempt, range(4))) == 1


def test_creating_tables_twice_is_safe(engine):
    create_tables(engine)
