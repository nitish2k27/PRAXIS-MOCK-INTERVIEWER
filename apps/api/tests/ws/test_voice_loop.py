"""End-to-end tests for the WebSocket voice loop, driven entirely by fakes.

A fake transport replays scripted client messages and records what the server sends, so the
full turn loop (open → VAD end-of-turn → STT → graph engine → TTS) and barge-in cancellation
are exercised without a real socket, model, or LLM. The interview engine is the real LangGraph
engine wired to fakes.
"""

from __future__ import annotations

import asyncio
import base64
import logging
from collections import deque
from collections.abc import AsyncIterator
from typing import Any

import pytest
from fastapi import WebSocketDisconnect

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
from praxis.voice.stt import FakeSTT
from praxis.voice.tts import FakeTTS
from praxis.voice.vad import FakeVAD
from praxis.ws.handlers import VoiceSession

SAMPLE_RATE = 16000
FRAME_100MS = b"\x11\x22" * 1600  # 100 ms at 16 kHz; bytes arbitrary (FakeVAD scripts probs)


def _audio_msg() -> dict[str, Any]:
    return {"type": "audio_chunk", "audio": base64.b64encode(FRAME_100MS).decode("ascii")}


class FakeTransport:
    def __init__(self, inbound: list[dict[str, Any]]) -> None:
        self._inbound: deque[dict[str, Any]] = deque(inbound)
        self.sent: list[dict[str, Any]] = []

    async def receive_json(self) -> Any:
        await asyncio.sleep(0)  # yield so an in-flight TTS task can interleave
        if not self._inbound:
            raise WebSocketDisconnect(code=1000)
        return self._inbound.popleft()

    async def send_json(self, data: Any) -> None:
        self.sent.append(data)
        await asyncio.sleep(0)


class BlockingTTS:
    """Completes the first `complete_first` calls normally, then yields one chunk and blocks
    forever — only cancellation can end the blocking call (used to exercise barge-in on the
    interviewer's response while letting the opening question finish)."""

    def __init__(self, complete_first: int = 0) -> None:
        self.calls: list[str] = []
        self._complete_first = complete_first

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        index = len(self.calls)
        self.calls.append(text)
        if index < self._complete_first:
            yield b"opening-pcm"
            return
        yield b"first-chunk-pcm"
        await asyncio.Event().wait()  # pragma: no cover - never completes


def _statuses(sent: list[dict[str, Any]]) -> list[str]:
    return [m["status"] for m in sent if m["type"] == "state_update"]


def _of_type(sent: list[dict[str, Any]], type_: str) -> list[dict[str, Any]]:
    return [m for m in sent if m["type"] == type_]


async def _engine(llm: FakeLLM, scorer: FakeScorer) -> InterviewEngine:
    store = FakeChromaStore()
    embeddings = FakeEmbeddings()
    await ingest(store, embeddings)
    retriever = HybridRetriever(store=store, embeddings=embeddings, reranker=FakeReranker())
    graph = build_interview_graph(
        llm=llm, scorer=scorer, retriever=retriever, synthesizer=FakeReportSynthesizer()
    )
    return InterviewEngine(graph)


def _initial(session_id: str) -> GraphState:
    return GraphState(
        session_id=session_id,
        archetype="faang-structured",
        competencies=[
            CompetencyState(name="leadership", weight=0.6),
            CompetencyState(name="teamwork", weight=0.4),
        ],
    )


async def test_opening_then_full_spoken_turn(caplog: pytest.LogCaptureFixture) -> None:
    llm = FakeLLM(
        [
            {"question": "To start, tell me about leading a team."},  # opening
            {"intent": "answer"},  # classify
            {"question": "Now, tell me about teamwork."},  # advance
        ]
    )
    engine = await _engine(llm, FakeScorer(default=0.9))
    # 1 speech frame + 7 silence frames (700 ms) => one end-of-turn.
    transport = FakeTransport([_audio_msg() for _ in range(8)])
    session = VoiceSession(
        transport=transport,
        stt=FakeSTT(["I led a launch with measurable results."]),
        vad=FakeVAD([0.9] + [0.1] * 7, sample_rate=SAMPLE_RATE),
        tts=FakeTTS(chunk_size=8),
        engine=engine,
        initial_state=_initial("sess-1"),
    )

    with caplog.at_level(logging.INFO, logger="praxis.ws.handlers"):
        await session.run()

    texts = [m["text"] for m in _of_type(transport.sent, "interviewer_text")]
    assert texts[0] == "To start, tell me about leading a team."
    assert texts[1] == "Now, tell me about teamwork."

    # The scored answer surfaced its rubric breakdown on the speaking update.
    speaking = [m for m in transport.sent if m.get("status") == "speaking"]
    scored = [m for m in speaking if m.get("scores") is not None]
    assert scored and scored[0]["scores"]["overall"] == pytest.approx(0.9)
    assert scored[0]["latency"] is not None
    assert any("turn_latency" in r.message for r in caplog.records)


async def test_barge_in_cancels_in_flight_tts() -> None:
    llm = FakeLLM(
        [
            {"question": "Tell me about leading a team."},
            {"intent": "answer"},
            {"question": "What was the measurable result?"},
        ]
    )
    engine = await _engine(llm, FakeScorer(default=0.2))
    # End a turn (8 frames) then a 9th speech frame arrives while the interviewer speaks.
    transport = FakeTransport([_audio_msg() for _ in range(9)])
    session = VoiceSession(
        transport=transport,
        stt=FakeSTT(["hi"]),
        vad=FakeVAD([0.9] + [0.1] * 7 + [0.9], sample_rate=SAMPLE_RATE),
        tts=BlockingTTS(complete_first=1),  # opening finishes; the response blocks until cancel
        engine=engine,
        initial_state=_initial("sess-2"),
    )

    await asyncio.wait_for(session.run(), timeout=2.0)

    assert "speaking" in _statuses(transport.sent)
    assert transport.sent[-1]["type"] == "state_update"
    assert transport.sent[-1]["status"] == "listening"
    # No interviewer audio after the barge-in (no double-talk, NFR-7).
    last_tts = max(
        (i for i, m in enumerate(transport.sent) if m["type"] == "tts_chunk"), default=-1
    )
    assert all(m["type"] != "tts_chunk" for m in transport.sent[last_tts + 1 :])


async def test_done_completes_round_and_persists() -> None:
    llm = FakeLLM([{"question": "Tell me about leading a team."}, {"intent": "done"}])
    engine = await _engine(llm, FakeScorer(default=0.7))
    transport = FakeTransport([_audio_msg() for _ in range(8)])

    completed: list[GraphState] = []

    async def on_complete(state: GraphState) -> None:
        completed.append(state)

    session = VoiceSession(
        transport=transport,
        stt=FakeSTT(["I think I'm done."]),
        vad=FakeVAD([0.9] + [0.1] * 7, sample_rate=SAMPLE_RATE),
        tts=FakeTTS(chunk_size=8),
        engine=engine,
        initial_state=_initial("sess-3"),
        on_complete=on_complete,
    )

    await asyncio.wait_for(session.run(), timeout=2.0)

    assert len(completed) == 1
    assert completed[0].round_complete is True
    # The loop ended on a round-complete idle update.
    assert transport.sent[-1]["status"] == "idle"
    assert transport.sent[-1]["round_complete"] is True
