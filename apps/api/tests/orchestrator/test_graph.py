"""End-to-end tests for the per-round interview graph, driven entirely by fakes."""

from __future__ import annotations

import pytest

from praxis.orchestrator.graph import InterviewEngine, build_interview_graph
from praxis.orchestrator.llm import FakeLLM
from praxis.reports.synthesize import FakeReportSynthesizer
from praxis.retrieval.chroma_store import FakeChromaStore
from praxis.retrieval.embeddings import FakeEmbeddings
from praxis.retrieval.hybrid import HybridRetriever
from praxis.retrieval.ingest import ingest
from praxis.retrieval.rerank import FakeReranker
from praxis.schemas.state import CompetencyState, GraphState
from praxis.scoring.scorer import FakeScorer


async def _retriever() -> HybridRetriever:
    store = FakeChromaStore()
    embeddings = FakeEmbeddings()
    await ingest(store, embeddings)  # seed the real corpora into the fake store
    return HybridRetriever(store=store, embeddings=embeddings, reranker=FakeReranker())


async def _engine(llm: FakeLLM, scorer: FakeScorer) -> InterviewEngine:
    graph = build_interview_graph(
        llm=llm,
        scorer=scorer,
        retriever=await _retriever(),
        synthesizer=FakeReportSynthesizer(),
    )
    return InterviewEngine(graph)


def _initial(session_id: str) -> GraphState:
    return GraphState(
        session_id=session_id,
        archetype="faang-structured",
        persona={"tone": "structured and rigorous"},
        competencies=[
            CompetencyState(name="leadership", weight=0.6),
            CompetencyState(name="teamwork", weight=0.4),
        ],
    )


async def test_start_produces_opening_question() -> None:
    llm = FakeLLM([{"question": "To start, tell me about a time you led a team."}])
    engine = await _engine(llm, FakeScorer(default=0.8))

    state = await engine.start(_initial("s1"))

    assert state.pending_kind == "question"
    assert state.pending_utterance == "To start, tell me about a time you led a team."
    assert state.current_question == state.pending_utterance
    assert state.questions_asked == 1
    assert state.is_start is False
    # The highest-weight competency (leadership) is asked first.
    assert state.current_competency == "leadership"
    assert [t.speaker for t in state.turns] == ["interviewer"]


async def test_strong_answer_advances_to_next_competency() -> None:
    llm = FakeLLM(
        [
            {"question": "Tell me about leading a team."},  # opening
            {"intent": "answer"},  # classify
            {"question": "Now, tell me about teamwork."},  # next-competency plan
        ]
    )
    engine = await _engine(llm, FakeScorer(default=0.9))  # strong → advance

    await engine.start(_initial("s2"))
    state = await engine.process_turn("s2", "I led a launch and shipped on time with metrics.")

    assert state.should_score is True
    assert state.last_score is not None
    assert state.last_score["overall"] == pytest.approx(0.9)
    assert state.pending_kind == "question"
    assert state.current_competency == "teamwork"  # moved on
    # leadership scored from the answer.
    leadership = next(c for c in state.competencies if c.name == "leadership")
    assert leadership.score == pytest.approx(0.9)


async def test_weak_answer_triggers_probe() -> None:
    llm = FakeLLM(
        [
            {"question": "Tell me about leading a team."},
            {"intent": "answer"},
            {"question": "What was the measurable outcome?"},  # probe
        ]
    )
    engine = await _engine(llm, FakeScorer(default=0.2))  # weak → probe

    await engine.start(_initial("s3"))
    state = await engine.process_turn("s3", "We did some stuff, it went okay I guess.")

    assert state.pending_kind == "probe"
    assert state.probe_depth == 1
    assert state.current_competency == "leadership"  # still on the same competency


async def test_clarification_is_not_scored() -> None:
    llm = FakeLLM(
        [
            {"question": "Tell me about leading a team."},
            {"intent": "clarification"},
            {"reply": "Sure — think of any time you guided others toward a goal."},
        ]
    )
    scorer = FakeScorer(default=0.5)
    engine = await _engine(llm, scorer)

    await engine.start(_initial("s4"))
    state = await engine.process_turn("s4", "What do you mean by leadership?")

    assert state.pending_kind == "clarify"
    assert state.should_score is False
    assert scorer.calls == []  # the scorer was never invoked on a non-answer
    assert state.questions_asked == 1  # no new question consumed


async def test_done_intent_ends_round_with_report() -> None:
    llm = FakeLLM([{"question": "Tell me about leading a team."}, {"intent": "done"}])
    engine = await _engine(llm, FakeScorer(default=0.7))

    await engine.start(_initial("s5"))
    state = await engine.process_turn("s5", "I think I'm done here.")

    assert state.round_complete is True
    assert state.report is not None
    assert state.pending_kind == "closing"
    # No answer was scored before quitting, so the round is incomplete.
    assert state.report["overall_band"] == "incomplete"
    assert state.round_score is None


async def test_full_round_covers_all_competencies_then_reports() -> None:
    llm = FakeLLM(
        [
            {"question": "Tell me about leading a team."},  # opening (leadership)
            {"intent": "answer"},  # turn 1 classify
            {"question": "Now tell me about teamwork."},  # advance to teamwork
            {"intent": "answer"},  # turn 2 classify -> no next competency -> report
        ]
    )
    engine = await _engine(llm, FakeScorer(default=0.8))

    await engine.start(_initial("s6"))
    await engine.process_turn("s6", "I led a launch with measurable results.")
    state = await engine.process_turn("s6", "I pair well and unblock teammates often.")

    assert state.round_complete is True
    assert state.round_score == pytest.approx(0.8)  # weighted mean of both 0.8 scores
    assert state.report["overall_band"] == "strong"
    assert all(c.score is not None for c in state.competencies)
    # Every competency was asked exactly once.
    assert all(c.asked_count == 1 for c in state.competencies)
