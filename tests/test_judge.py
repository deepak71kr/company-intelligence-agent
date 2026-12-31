import json

import pytest

from app.judge import CHECKS, NOT_ENOUGH, Answer, Judge, JudgeUnavailable, SignalText, decide

QUOTE = "Hiring 40 support agents"
SOURCES = ["news", "website", "github"]


def signals(count=3):
    return [
        SignalText(f"S{i}", SOURCES[i], f"https://{i}.example", f"{QUOTE} in Pune, says {i}")
        for i in range(count)
    ]


def answer(scores=(2, 2, 2, 2, 2), quote=QUOTE, signal_id="S0", **changes):
    checks = [
        {"name": name, "score": score, "explanation": "Because.",
         "evidence": [{"signal_id": signal_id, "quote": quote}] if score is not None else []}
        for name, score in zip(CHECKS, scores, strict=True)
    ]  # fmt: skip
    for check in checks:
        check["score"] = check["score"] or 0
    return {
        "checks": checks, "fit_call": "Good fit", "confidence": 95,
        "reasoning": "Strong hiring outweighs the unknowns.",
        "follow_up_question": "Which tasks are manual?", "unrelated_signals": [],
    } | changes  # fmt: skip


def judged(count=3, **kwargs):
    return decide(Answer.model_validate(answer(**kwargs)), signals(count), "test")


@pytest.mark.parametrize(
    ("scores", "fit"),
    [((2, 2, 2, 1, 1), "Good fit"), ((1, 1, 1, 1, 0), "Maybe"), ((1, 1, 1, 0, 0), "Not a fit")],
)
def test_fit_comes_from_scores(scores, fit):
    assert judged(scores=scores).fit == fit


@pytest.mark.parametrize(("sources", "confidence"), [(1, 40), (2, 65), (3, 90)])
def test_few_sources_limit_confidence(sources, confidence):
    assert judged(count=sources).confidence == confidence


@pytest.mark.parametrize("bad", [{"quote": "Raised $90 million"}, {"signal_id": "S99"}])
def test_invented_evidence_is_rejected(bad):
    decision = judged(**bad)
    assert decision.fit == NOT_ENOUGH
    assert decision.confidence <= 30
    assert all(check["score"] is None for check in decision.checks)


def test_signals_about_another_company_do_not_count():
    assert judged(unrelated_signals=["S1", "S2"]).confidence == 40


@pytest.mark.parametrize("scores", [(2, 2, 2, 2, 0), (2, 2, 0, 2, 2)])
def test_a_deal_breaker_rules_out_good_fit(scores):
    assert judged(scores=scores, fit_call="Maybe").fit == "Maybe"


def test_disagreement_takes_the_cautious_call_and_lowers_confidence():
    decision = judged(fit_call="Not a fit")
    assert (decision.fit, decision.confidence) == ("Not a fit", 75)


def test_very_low_confidence_makes_no_call():
    decision = judged(count=1, scores=(2, 2, 2, None, None), fit_call="Not a fit")
    assert (decision.fit, decision.confidence) == (NOT_ENOUGH, 5)


def test_unknown_checks_lower_confidence():
    decision = judged(scores=(2, 2, 2, 2, None))
    assert (decision.fit, decision.confidence) == ("Good fit", 80)


async def test_no_signals_means_no_ai_call():
    async def must_not_run(*_):
        raise AssertionError

    assert (await Judge([("ai", must_not_run)]).judge("Fake", [])).fit == NOT_ENOUGH


async def test_backup_ai_is_used_after_a_limit_or_a_bad_answer(monkeypatch):
    monkeypatch.setattr("app.judge.PAUSE_SECONDS", 0)

    async def limited(*_):
        raise RuntimeError("429")

    async def nonsense(*_):
        return "not json"

    async def working(*_):
        return json.dumps(answer())

    services = [("first", limited), ("second", nonsense), ("third", working)]
    assert (await Judge(services).judge("Zomato", signals())).model == "third"
    with pytest.raises(JudgeUnavailable):
        await Judge(services[:2]).judge("Zomato", signals())


async def test_a_short_limit_is_retried_after_a_pause(monkeypatch):
    monkeypatch.setattr("app.judge.PAUSE_SECONDS", 0)
    answers = iter([RuntimeError("429"), json.dumps(answer())])

    async def limited_once(_instructions, question):
        assert "https://" not in question  # links stay out of the prompt
        result = next(answers)
        if isinstance(result, Exception):
            raise result
        return result

    decision = await Judge([("ai", limited_once)]).judge("Zomato", signals())
    assert decision.checks[0]["evidence"][0]["url"] == "https://0.example"
