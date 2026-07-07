"""WebSocket voice loop for the live interview session.

The handler stays thin: `session_endpoint` authenticates, loads the screened session into the
initial `GraphState`, and hands the socket to `VoiceSession`, which runs the turn loop against a
transport-agnostic interface so it can be tested without a real socket. The loop is:

    open round (speak opening question)
    audio_chunk → VAD → (end-of-turn) STT finalize → engine.process_turn → stream tts_chunk

The interview logic lives entirely in the LangGraph engine (Phase 3); this file owns only
transport, turn-taking, barge-in (candidate speech during TTS cancels in-flight synthesis within
`bargein_cancel_ms`, NFR-4, and never talks over the candidate, NFR-7), per-turn latency
instrumentation (NFR-1 legs, logged per NFR-21), announcing round transitions, and persistence
when the whole session completes (Phase 4: all planned rounds done).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from time import perf_counter
from typing import Any, Protocol

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from praxis.auth.cookies import ACCESS_COOKIE
from praxis.auth.jwt import TokenError, decode_token
from praxis.db.models import CompanyProfile, InterviewSession, User
from praxis.db.session import SessionLocal
from praxis.orchestrator.bootstrap import initial_state_from_session
from praxis.orchestrator.graph import InterviewEngine, get_interview_engine
from praxis.reports.persist import persist_completed_session
from praxis.schemas.state import GraphState
from praxis.schemas.ws import (
    AudioChunkIn,
    ClientMessage,
    ControlIn,
    InterviewerTextOut,
    RoundTransitionOut,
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

OnComplete = Callable[[GraphState], Awaitable[None]]


class Transport(Protocol):
    """The subset of a WebSocket the loop needs. FastAPI's `WebSocket` satisfies it."""

    async def receive_json(self) -> Any: ...

    async def send_json(self, data: Any) -> None: ...


class VoiceSession:
    """One live spoken interview turn loop over a single connection, driven by the graph."""

    def __init__(
        self,
        *,
        transport: Transport,
        stt: STTAdapter,
        vad: VADAdapter,
        tts: TTSAdapter,
        engine: InterviewEngine,
        initial_state: GraphState,
        on_complete: OnComplete | None = None,
        bargein_cancel_ms: int | None = None,
        latency_ceiling_ms: int | None = None,
    ) -> None:
        from praxis.config import settings

        self._transport = transport
        self._stt = stt
        self._vad = vad
        self._tts = tts
        self._engine = engine
        self._initial_state = initial_state
        self._session_id = initial_state.session_id
        self._on_complete = on_complete
        self._bargein_cancel_ms = bargein_cancel_ms or settings.bargein_cancel_ms
        self._latency_ceiling_ms = latency_ceiling_ms or settings.latency_ceiling_ms

        self._status: str = "idle"
        self._buffer = b""
        self._complete = False
        self._speak_task: asyncio.Task[None] | None = None

    async def run(self) -> None:
        self._vad.reset()
        try:
            await self._open()
            while not self._complete:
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

    # --- round open ---------------------------------------------------------------------

    async def _open(self) -> None:
        # Speak the opening question synchronously: the candidate cannot answer until they have
        # heard it, so there is nothing to barge in on yet, and this keeps the turn loop simple.
        self._status = "thinking"
        state = await self._engine.start(self._initial_state)
        await self._transport_send(InterviewerTextOut(text=state.pending_utterance))
        self._status = "speaking"
        await self._speak(state, timing=None)

    # --- inbound handling ---------------------------------------------------------------

    async def _handle_audio(self, message: AudioChunkIn) -> None:
        result = await self._vad.process(message.audio)
        if self._status == "speaking":
            if result.is_speech:
                await self._barge_in()
                self._buffer = message.audio
        elif self._status == "listening":
            self._buffer += message.audio
            if result.end_of_turn:
                await self._handle_turn()

    async def _handle_control(self, message: ControlIn) -> None:
        # `skip` drops current speech and reopens the turn; other actions land in a later phase.
        if message.action == "skip":
            await self._cancel_speech()
            self._reset_turn()
            await self._transport_send(StateUpdateOut(status="listening"))

    # --- turn handling ------------------------------------------------------------------

    async def _handle_turn(self) -> None:
        t_end = perf_counter()
        self._status = "thinking"
        await self._transport_send(StateUpdateOut(status="thinking"))

        transcript = await self._stt.transcribe(self._buffer, is_final=True)
        t_stt = perf_counter()

        state = await self._engine.process_turn(self._session_id, transcript.text)
        t_reason = perf_counter()

        if state.session_complete and self._on_complete is not None:
            await self._on_complete(state)

        # A round transition (staged inside this same invocation) is announced before the new
        # round's opening question so the client can update its top-bar and show a banner.
        if state.pending_round_transition is not None:
            tr = state.pending_round_transition
            await self._transport_send(
                RoundTransitionOut(
                    round_type=tr.round_type,
                    round_label=tr.round_label,
                    round_index=tr.round_index,
                    total_rounds=tr.total_rounds,
                    intro=tr.intro,
                )
            )

        await self._transport_send(InterviewerTextOut(text=state.pending_utterance))
        self._status = "speaking"
        self._buffer = b""
        self._vad.reset()
        self._speak_task = asyncio.create_task(
            self._speak(state, timing=(t_end, t_stt, t_reason), transcript=transcript.text)
        )

    # --- speaking -----------------------------------------------------------------------

    async def _speak(
        self,
        state: GraphState,
        *,
        timing: tuple[float, float, float] | None,
        transcript: str | None = None,
    ) -> None:
        seq = 0
        try:
            async for chunk in self._tts.synthesize(state.pending_utterance):
                if seq == 0:
                    await self._send_speaking_update(state, timing, transcript)
                await self._transport_send(TtsChunkOut(audio=chunk, seq=seq))
                seq += 1
        except asyncio.CancelledError:
            raise  # barge-in / skip cut us off; stay silent (NFR-7)
        else:
            await self._finish_speaking(state)

    async def _send_speaking_update(
        self,
        state: GraphState,
        timing: tuple[float, float, float] | None,
        transcript: str | None,
    ) -> None:
        latency: TurnLatency | None = None
        if timing is not None:
            t_end, t_stt, t_reason = timing
            now = perf_counter()
            latency = TurnLatency(
                stt_finalize_ms=(t_stt - t_end) * 1000,
                reasoning_ms=(t_reason - t_stt) * 1000,
                tts_first_byte_ms=(now - t_reason) * 1000,
                total_ms=(now - t_end) * 1000,
            )
            self._log_latency(latency)
        await self._transport_send(
            StateUpdateOut(
                status="speaking",
                transcript=transcript,
                latency=latency,
                intent=state.last_intent,
                scores=state.last_score if state.should_score else None,
                round_complete=state.round_complete,
                round_score=state.round_score,
                round_type=state.round_type,
                round_index=state.current_round_index,
                total_rounds=len(state.round_plan) or None,
                session_complete=state.session_complete,
            )
        )

    async def _finish_speaking(self, state: GraphState) -> None:
        if state.session_complete:
            self._complete = True
            self._status = "idle"
            await self._transport_send(
                StateUpdateOut(
                    status="idle",
                    round_complete=True,
                    round_score=state.round_score,
                    session_complete=True,
                    round_type=state.round_type,
                    round_index=state.current_round_index,
                    total_rounds=len(state.round_plan) or None,
                )
            )
        else:
            self._reset_turn()
            await self._transport_send(StateUpdateOut(status="listening"))

    # --- speech control -----------------------------------------------------------------

    async def _barge_in(self) -> None:
        await self._cancel_speech()
        self._status = "listening"
        self._vad.reset()
        await self._transport_send(StateUpdateOut(status="listening"))

    async def _cancel_speech(self) -> None:
        task = self._speak_task
        if task is None or task.done():
            return
        task.cancel()
        try:
            await asyncio.wait_for(task, timeout=self._bargein_cancel_ms / 1000)
        except (asyncio.CancelledError, TimeoutError):
            pass
        finally:
            self._speak_task = None

    async def _drain_speak(self) -> None:
        task = self._speak_task
        if task is None or task.done():
            return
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

    async def _transport_send(self, message: BaseModel) -> None:
        await self._transport.send_json(message.model_dump(mode="json"))


# --- endpoint ---------------------------------------------------------------------------


async def _authenticate(websocket: WebSocket, db: AsyncSession) -> User | None:
    token = websocket.cookies.get(ACCESS_COOKIE)
    if not token:
        return None
    try:
        payload = decode_token(token, "access")
    except TokenError:
        return None
    user = await db.get(User, payload["sub"])
    return user


async def _persist(state: GraphState) -> None:
    async with SessionLocal() as session:
        await persist_completed_session(session, state)
        await session.commit()


@router.websocket("/ws/session")
async def session_endpoint(websocket: WebSocket, session_id: str = Query(...)) -> None:
    async with SessionLocal() as db:
        user = await _authenticate(websocket, db)
        if user is None:
            await websocket.close(code=1008)
            return
        interview = await db.get(InterviewSession, session_id)
        if interview is None or interview.user_id != user.id:
            await websocket.close(code=1008)
            return
        profile = (
            await db.get(CompanyProfile, interview.company_profile_id)
            if interview.company_profile_id
            else None
        )
        initial_state = initial_state_from_session(interview, profile)

    await websocket.accept()
    session = VoiceSession(
        transport=websocket,
        stt=get_stt(),
        vad=get_vad(),
        tts=get_tts(),
        engine=get_interview_engine(),
        initial_state=initial_state,
        on_complete=_persist,
    )
    await session.run()
