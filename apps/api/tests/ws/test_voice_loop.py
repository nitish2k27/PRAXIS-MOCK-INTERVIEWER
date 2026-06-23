"""End-to-end tests for the WebSocket voice loop, driven entirely by fakes.

A fake transport replays scripted client messages and records what the server sends, so
the full turn loop (VAD end-of-turn → STT → responder → TTS) and barge-in cancellation are
exercised without a real socket, model, or LLM.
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

from praxis.orchestrator.llm import FakeLLM
from praxis.voice.stt import FakeSTT
from praxis.voice.tts import FakeTTS
from praxis.voice.vad import FakeVAD
from praxis.ws.handlers import VoiceSession

SAMPLE_RATE = 16000
FRAME_100MS = b"\x11\x22" * 1600  # 100 ms at 16 kHz; bytes are arbitrary (FakeVAD scripts probs)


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
    """Yields one chunk then blocks forever — only cancellation can end it."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        self.calls.append(text)
        yield b"first-chunk-pcm"
        await asyncio.Event().wait()  # pragma: no cover - never completes


def _statuses(sent: list[dict[str, Any]]) -> list[str]:
    return [m["status"] for m in sent if m["type"] == "state_update"]


def _of_type(sent: list[dict[str, Any]], type_: str) -> list[dict[str, Any]]:
    return [m for m in sent if m["type"] == type_]


async def test_full_spoken_turn(caplog: pytest.LogCaptureFixture) -> None:
    # 1 speech frame + 7 silence frames (700 ms) => one end-of-turn.
    inbound = [_audio_msg() for _ in range(8)]
    transport = FakeTransport(inbound)
    session = VoiceSession(
        transport=transport,
        stt=FakeSTT(["hello world"]),
        vad=FakeVAD([0.9] + [0.1] * 7, sample_rate=SAMPLE_RATE),
        tts=FakeTTS(chunk_size=4),
        llm=FakeLLM([{"reply": "Nice to meet you."}]),
    )

    with caplog.at_level(logging.INFO, logger="praxis.ws.handlers"):
        await session.run()

    # The interviewer echoes the transcript and appends the LLM reply.
    (text_msg,) = _of_type(transport.sent, "interviewer_text")
    assert text_msg["text"] == "You said: hello world. Nice to meet you."

    # TTS streamed, and the chunks reassemble to the spoken reply.
    chunks = [base64.b64decode(m["audio"]) for m in _of_type(transport.sent, "tts_chunk")]
    assert chunks  # at least one chunk
    assert b"".join(chunks) == text_msg["text"].encode()

    # Status progressed listening → thinking → speaking → listening.
    assert _statuses(transport.sent) == ["listening", "thinking", "speaking", "listening"]

    # The speaking update carries a latency breakdown, and it was logged (NFR-21).
    (speaking,) = [m for m in transport.sent if m.get("status") == "speaking"]
    assert speaking["latency"] is not None
    assert set(speaking["latency"]) == {
        "stt_finalize_ms",
        "reasoning_ms",
        "tts_first_byte_ms",
        "total_ms",
    }
    assert any("turn_latency" in r.message for r in caplog.records)


async def test_barge_in_cancels_in_flight_tts() -> None:
    # End a turn (8 frames) then a 9th speech frame arrives while the interviewer speaks.
    inbound = [_audio_msg() for _ in range(9)]
    transport = FakeTransport(inbound)
    session = VoiceSession(
        transport=transport,
        stt=FakeSTT(["hi"]),
        vad=FakeVAD([0.9] + [0.1] * 7 + [0.9], sample_rate=SAMPLE_RATE),
        tts=BlockingTTS(),  # would stream forever if not cancelled
        llm=FakeLLM([{"reply": "ok"}]),
    )

    # If barge-in fails to cancel, BlockingTTS never returns and this times out.
    await asyncio.wait_for(session.run(), timeout=2.0)

    # We started speaking, then barge-in returned us to listening as the final state.
    assert "speaking" in _statuses(transport.sent)
    assert transport.sent[-1]["type"] == "state_update"
    assert transport.sent[-1]["status"] == "listening"

    # No interviewer audio is emitted after the barge-in (no double-talk, NFR-7).
    last_tts_index = max(
        (i for i, m in enumerate(transport.sent) if m["type"] == "tts_chunk"), default=-1
    )
    assert transport.sent[last_tts_index + 1 :]  # something (the listening update) follows
    assert all(m["type"] != "tts_chunk" for m in transport.sent[last_tts_index + 1 :])


async def test_skip_control_stops_speech() -> None:
    inbound = [_audio_msg() for _ in range(8)] + [{"type": "control", "action": "skip"}]
    transport = FakeTransport(inbound)
    session = VoiceSession(
        transport=transport,
        stt=FakeSTT(["question?"]),
        vad=FakeVAD([0.9] + [0.1] * 7, sample_rate=SAMPLE_RATE),
        tts=BlockingTTS(),
        llm=FakeLLM([{"reply": "sure"}]),
    )

    await asyncio.wait_for(session.run(), timeout=2.0)

    assert transport.sent[-1]["status"] == "listening"
