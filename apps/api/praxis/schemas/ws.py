"""WebSocket message protocol for the live interview session (docs/01 §10).

One WSS connection per active interview; audio streams continuously both ways. Messages
are JSON envelopes discriminated on `type`:
- client→server: `audio_chunk` (mic PCM), `control` (pause/resume/skip/repeat).
- server→client: `tts_chunk` (interviewer PCM), `interviewer_text`, `state_update`.

Audio payloads are raw 16-bit mono PCM `bytes` in Python (so the WS handler passes them
straight through) and base64 strings on the wire, so the envelopes round-trip as JSON.
`TurnLatency` carries the per-turn budget legs (NFR-1 target ≤ 1200 ms; instrumented per
NFR-21).
"""

from __future__ import annotations

import base64
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, PlainSerializer


def _decode_audio(value: object) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, str):
        return base64.b64decode(value)
    raise TypeError("audio must be bytes or a base64 string")


# Raw PCM bytes in memory; base64 string when serialized to JSON.
AudioBytes = Annotated[
    bytes,
    BeforeValidator(_decode_audio),
    PlainSerializer(
        lambda b: base64.b64encode(b).decode("ascii"), return_type=str, when_used="json"
    ),
]


class TurnLatency(BaseModel):
    """Per-turn latency budget legs, in milliseconds (NFR-1 / NFR-21)."""

    stt_finalize_ms: float = 0.0
    reasoning_ms: float = 0.0
    tts_first_byte_ms: float = 0.0
    total_ms: float = 0.0


# --- client → server -------------------------------------------------------------------


class AudioChunkIn(BaseModel):
    type: Literal["audio_chunk"] = "audio_chunk"
    audio: AudioBytes  # 16-bit mono PCM frame at settings.audio_sample_rate
    seq: int = 0


class ControlIn(BaseModel):
    type: Literal["control"] = "control"
    action: Literal["pause", "resume", "skip", "repeat"]


ClientMessage = Annotated[AudioChunkIn | ControlIn, Field(discriminator="type")]


# --- server → client -------------------------------------------------------------------


class TtsChunkOut(BaseModel):
    type: Literal["tts_chunk"] = "tts_chunk"
    audio: AudioBytes  # 16-bit mono PCM at settings.tts_sample_rate
    seq: int = 0


class InterviewerTextOut(BaseModel):
    type: Literal["interviewer_text"] = "interviewer_text"
    text: str
    final: bool = True  # partial vs. final interviewer transcript line


class RoundTransitionOut(BaseModel):
    """Announces the controller advancing to a new round (Phase 4), before its opening question."""

    type: Literal["round_transition"] = "round_transition"
    round_type: str
    round_label: str
    round_index: int  # 0-based index into the round plan
    total_rounds: int
    intro: str = ""


class StateUpdateOut(BaseModel):
    type: Literal["state_update"] = "state_update"
    status: Literal["idle", "listening", "thinking", "speaking"]
    transcript: str | None = None  # last finalized candidate transcript, if any
    latency: TurnLatency | None = None
    # Interview/round signals. `scores` is the rubric breakdown for a scored answer;
    # `round_complete` flips true when a round finishes and `round_score` carries its aggregate.
    intent: str | None = None
    scores: dict[str, Any] | None = None
    round_complete: bool = False
    round_score: float | None = None
    # Multi-round controller signals (Phase 4): which round is live and whether the whole session
    # (all planned rounds) is done. The SPA renders "Round {round_index+1} of {total_rounds}".
    round_type: str | None = None
    round_index: int | None = None
    total_rounds: int | None = None
    session_complete: bool = False


ServerMessage = Annotated[
    TtsChunkOut | InterviewerTextOut | StateUpdateOut | RoundTransitionOut,
    Field(discriminator="type"),
]
