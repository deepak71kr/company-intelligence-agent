import pytest
from sqlalchemy import func, select

from app.db import start_run
from app.judge import Judge, JudgeUnavailable, no_evidence_decision
from app.models import Company, Run, Signal, Verdict
from app.pipeline import MAX_ATTEMPTS, Pipeline
from app.research import Research
from app.sheet import HEADERS, CompanySheet
from app.sources.common import Finding
from tests.test_sheet import FakeWorksheet

STATUS, FIT = HEADERS.index("Status"), HEADERS.index("Fit")


class FakeJudge(Judge):
    def __init__(self):
        self.available, self.calls = True, []

    async def judge(self, company, signals):
        if not self.available:
            raise JudgeUnavailable
        self.calls.append(company)
        return no_evidence_decision()


class World:
    """A Sheet, database, research and AI that all live in memory."""

    def __init__(self, engine, session, rows):
        self.session, self.worksheet = session, FakeWorksheet([HEADERS, *rows])
        self.judge, self.researched, self.on_research = FakeJudge(), [], lambda name: None
        self.pipeline = Pipeline(engine, CompanySheet(self.worksheet), self.judge, self.research)

    async def research(self, name, website):
        self.researched.append(name)
        self.on_research(name)
        found = "https://zomato.com" if "zomato" in name.casefold() else None
        return Research(website or found, [Finding("news", True, "https://n", f"{name} grows")])

    async def run(self) -> Run:
        run = start_run(self.session, "test", lock_seconds=60)
        await self.pipeline.run(run.id)
        self.session.expire_all()
        return run

    def column(self, index):
        return [row[index] if len(row) > index else "" for row in self.worksheet.values[1:]]

    def count(self, model):
        return self.session.scalar(select(func.count()).select_from(model))


@pytest.fixture
def world(engine, session):
    return lambda *rows: World(engine, session, [list(row) for row in rows])


async def test_new_rows_get_verdicts_and_a_rerun_does_nothing(world):
    w = world(["Zomato"], ["Acme"])
    run = await w.run()
    assert (run.status, run.counts) == ("finished", {"judged": 2})
    assert w.column(STATUS) == ["Done", "Done"]
    writes = w.worksheet.writes
    await w.run()
    assert (len(w.judge.calls), w.worksheet.writes, w.count(Verdict)) == (2, writes, 2)


async def test_duplicates_share_one_record(world):
    w = world(["Zomato"], ["Zomato", "zomato.com"], ["ZOMATO Ltd"])
    await w.run()
    assert (w.count(Company), len(w.judge.calls)) == (1, 1)
    assert w.column(STATUS) == ["Done"] * 3


async def test_row_added_during_a_run_is_included(world):
    w = world(["Zomato"])
    w.on_research = lambda n: n == "Zomato" and w.worksheet.values.append(["Late Ltd"])
    await w.run()
    assert w.column(STATUS) == ["Done", "Done"]


async def test_one_bad_company_does_not_stop_the_rest(world):
    w = world(["Broken"], ["Acme"])

    def explode(name):
        if name == "Broken":
            raise RuntimeError("private detail")

    w.on_research = explode
    run = await w.run()
    assert run.counts == {"failed": 1, "judged": 1}
    assert w.column(STATUS) == ["Problem; will retry", "Done"]
    for _ in range(MAX_ATTEMPTS):
        await w.run()
    assert w.column(STATUS)[0] == "Failed after 3 tries (RuntimeError)"
    assert w.researched.count("Broken") == MAX_ATTEMPTS


async def test_ai_limit_waits_and_reuses_saved_signals(world):
    w = world(["Acme"])
    w.judge.available = False
    assert (await w.run()).counts == {"waiting": 1}
    assert w.column(STATUS) == ["Waiting for the AI service; will retry"]
    w.judge.available = True
    await w.run()
    assert w.column(STATUS) == ["Done"]
    assert (w.researched, w.count(Signal)) == (["Acme"], 1)


async def test_changed_company_name_replaces_the_old_verdict(world):
    w = world(["Zomato"])
    await w.run()
    w.worksheet.values[1][0] = "Acme"
    await w.run()
    assert w.judge.calls == ["Zomato", "Acme"]


async def test_sheet_outage_fails_the_run_but_frees_the_lock(world):
    w = world(["Acme"])
    working = w.worksheet.get_all_values
    w.worksheet.get_all_values = lambda: 1 / 0
    assert (await w.run()).status == "failed"
    w.worksheet.get_all_values = working
    assert (await w.run()).status == "finished"


async def test_typing_refresh_researches_again(world):
    w = world(["Zomato"], ["Acme"])
    await w.run()
    w.worksheet.values[1][STATUS] = "Refresh"
    await w.run()
    assert w.researched == ["Zomato", "Acme", "Zomato"]
    assert w.column(STATUS) == ["Done", "Done"]
    assert (w.count(Company), w.count(Verdict), w.count(Signal)) == (2, 2, 2)


async def test_website_found_only_on_refresh_does_not_duplicate(world):
    w = world(["Acme"])
    await w.run()
    original = w.research

    async def finds_website(name, website):
        return Research("https://acme.com", (await original(name, website)).findings)

    w.pipeline._research = finds_website
    w.worksheet.values[1][STATUS] = "refresh"
    await w.run()
    await w.run()
    assert (w.count(Company), w.count(Verdict), len(w.researched)) == (1, 1, 2)
    assert w.column(STATUS) == ["Done"]
