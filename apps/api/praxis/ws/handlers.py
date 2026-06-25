"""WebSocket voice loop for the live interview session.

The handler stays thin: `session_endpoint` accepts the socket and hands it to
`VoiceSession`, which runs the turn loop against a transport-agnostic interface so it can
be tested without a real socket. The loop is:

    audio_chunk → VAD → (end-of-turn) STT finalize → responder → stream tts_chunk

with barge-in (candidate speech during TTS cancels in-flight synthesis within
`bargein_cancel_ms`, NFR-4, and never talks over the candidate, NFR-7) and per-turn
latency instrumentation (NFR-1 legs, logged per NFR-21).

The responder is a Phase-2 placeholder — an echo plus one LLM call. Phase 3 replaces it
with the LangGraph round loop; the rest of this machinery stays.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from time import perf_counter
from typing import Any, Protocol

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, TypeAdapter

from praxis.orchestrator.llm import LLMAdapter, get_llm
from praxis.schemas.ws import (
    AudioChunkIn,
    ClientMessage,
    ControlIn,
    InterviewerTextOut,
    StateUpdateOut,
    TtsChunkOut,
    TurnLatency,
)
from praxis.voice.stt import STTAdapter, get_stt
from praxis.voice.tts import TTSAdapter, get_tts
from praxis.voice.vad import VADAdapter, get_vad

logger = logging.getLogger(__name__)

router = APIRouter()

_client_adapter: TypeAdapter[AudioChunkIn | ControlIn] = TypeAdapter(ClientMessage)

_RESPONDER_SYSTEM = (
    "You are a friendly mock interviewer in a spoken interview. "
    "Keep replies to one short, natural sentence."
)


class _Reply(BaseModel):
    """Placeholder responder output (Phase 2). Phase 3 supersedes this with the graph."""

    reply: str


class Transport(Protocol):
    """The subset of a WebSocket the loop needs. FastAPI's `WebSocket` satisfies it."""

    async def receive_json(self) -> Any: ...

    async def send_json(self, data: Any) -> None: ...


class VoiceSession:
    """One live spoken interview turn loop over a single connection."""

    def __init__(
        self,
        *,
        transport: Transport,
        stt: STTAdapter,
        vad: VADAdapter,
        tts: TTSAdapter,
        llm: LLMAdapter,
        bargein_cancel_ms: int | None = None,
        latency_ceiling_ms: int | None = None,
    ) -> None:
        from praxis.config import settings

        self._transport = transport
        self._stt = stt
        self._vad = vad
        self._tts = tts
        self._llm = llm
        self._bargein_cancel_ms = bargein_cancel_ms or settings.bargein_cancel_ms
        self._latency_ceiling_ms = latency_ceiling_ms or settings.latency_ceiling_ms

        self._status: str = "idle"
        self._buffer = b""
        self._last_reply = ""
        self._speak_task: asyncio.Task[None] | None = None

    async def run(self) -> None:
        self._status = "listening"
        self._vad.reset()
        await self._send(StateUpdateOut(status="listening"))
        try:
            while True:
                raw = await self._transport.receive_json()
                message = _client_adapter.validate_python(raw)
                if isinstance(message, ControlIn):
                    await self._handle_control(message)
                else:
                    await self._handle_audio(message)
        except WebSocketDisconnect:
            pass
        finally:
            await self._drain_speak()

    # --- inbound handling ---------------------------------------------------------------

    async def _handle_audio(self, message: AudioChunkIn) -> None:
        result = await self._vad.process(message.audio)
        if self._status == "speaking":
            # Barge-in: candidate speech while we talk cancels TTS and reopens the turn.
            if result.is_speech:
                await self._barge_in()
                self._buffer = message.audio
        elif self._status == "listening":
            self._buffer += message.audio
            if result.end_of_turn:
                await self._handle_turn()

    async def _handle_control(self, message: ControlIn) -> None:
        # Phase 2 wires only `skip` (drop current speech, reopen the turn); `repeat`,
        # `pause`, and `resume` are accepted but handled in Phase 3.
        if message.action == "skip":
            await self._cancel_speech()
            self._reset_turn()
            await self._send(StateUpdateOut(status="listening"))

    # --- turn handling ------------------------------------------------------------------

    async def _handle_turn(self) -> None:
        t_end = perf_counter()
        self._status = "thinking"
        await self._send(StateUpdateOut(status="thinking"))

        transcript = await self._stt.transcribe(self._buffer, is_final=True)
        t_stt = perf_counter()

        reply = await self._respond(transcript.text)
        t_reason = perf_counter()
        self._last_reply = reply

        await self._send(InterviewerTextOut(text=reply))
        self._status = "speaking"
        self._buffer = b""
        self._vad.reset()
        self._speak_task = asyncio.create_task(
            self._speak(
                reply, transcript=transcript.text, t_end=t_end, t_stt=t_stt, t_reason=t_reason
            )
        )

    async def _respond(self, transcript: str) -> str:
        result = await self._llm.complete_json(
            prompt=(
                f"The candidate just said: {transcript!r}.\n"
                'Reply as a JSON object of the form {"reply": "<one short spoken sentence>"}.'
            ),
            schema=_Reply,
            system=_RESPONDER_SYSTEM,
        )
        return f"You said: {transcript}. {result.reply}".strip()

    async def _speak(
        self, text: str, *, transcript: str, t_end: float, t_stt: float, t_reason: float
    ) -> None:
        seq = 0
        try:
            async for chunk in self._tts.synthesize(text):
                if seq == 0:
                    # First byte is ready: record the latency before emitting any audio so
                    # the "speaking" state (and its breakdown) is reported even if a
                    # barge-in cancels us immediately after.
                    now = perf_counter()
                    latency = TurnLatency(
                        stt_finalize_ms=(t_stt - t_end) * 1000,
                        reasoning_ms=(t_reason - t_stt) * 1000,
                        tts_first_byte_ms=(now - t_reason) * 1000,
                        total_ms=(now - t_end) * 1000,
                    )
                    self._log_latency(latency)
                    await self._send(
                        StateUpdateOut(status="speaking", transcript=transcript, latency=latency)
                    )
                await self._send(TtsChunkOut(audio=chunk, seq=seq))
                seq += 1
        except asyncio.CancelledError:
            # Barge-in / skip cut us off mid-sentence; stay silent (NFR-7).
            raise
        else:
            # Finished speaking naturally; reopen the floor.
            self._reset_turn()
            await self._send(StateUpdateOut(status="listening"))

    # --- speech control -----------------------------------------------------------------

    async def _barge_in(self) -> None:
        await self._cancel_speech()
        self._status = "listening"
        self._vad.reset()
        await self._send(StateUpdateOut(status="listening"))

    async def _cancel_speech(self) -> None:
        task = self._speak_task
        if task is None or task.done():
            return
        task.cancel()
        try:
            # Bound the wait to the barge-in budget (NFR-4).
            await asyncio.wait_for(task, timeout=self._bargein_cancel_ms / 1000)
        except (asyncio.CancelledError, TimeoutError):
            pass
        finally:
            self._speak_task = None

    async def _drain_speak(self) -> None:
        task = self._speak_task
        if task is None or task.done():
            return
        # Connection teardown: let the in-flight speech finish; ignore send failures.
        with contextlib.suppress(Exception):
            await task

    def _reset_turn(self) -> None:
        self._status = "listening"
        self._buffer = b""
        self._vad.reset()

    # --- helpers ------------------------------------------------------------------------

    def _log_latency(self, latency: TurnLatency) -> None:
        logger.info("turn_latency %s", latency.model_dump_json())
        if latency.total_ms > self._latency_ceiling_ms:
            logger.warning(
                "turn latency %.0f ms exceeded ceiling %d ms",
                latency.total_ms,
                self._latency_ceiling_ms,
            )

    async def _send(self, message: BaseModel) -> None:
        await self._transport.send_json(message.model_dump(mode="json"))


@router.websocket("/ws/session")
async def session_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    session = VoiceSession(
        transport=websocket,
        stt=get_stt(),
        vad=get_vad(),
        tts=get_tts(),
        llm=get_llm(),
    )
    await session.run()
