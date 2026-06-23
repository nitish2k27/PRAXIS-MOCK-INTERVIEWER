"""Serialization tests for the WebSocket protocol models."""

from __future__ import annotations

import base64

from pydantic import TypeAdapter

from praxis.schemas.ws import (
    AudioChunkIn,
    ClientMessage,
    ControlIn,
    InterviewerTextOut,
    ServerMessage,
    StateUpdateOut,
    TtsChunkOut,
    TurnLatency,
)

_client_adapter: TypeAdapter[object] = TypeAdapter(ClientMessage)
_server_adapter: TypeAdapter[object] = TypeAdapter(ServerMessage)

PCM = b"\x00\x01\x02\x03\xff\xfe"  # non-utf8 bytes: must survive JSON via base64


def test_audio_chunk_keeps_raw_bytes_in_python() -> None:
    msg = AudioChunkIn(audio=PCM, seq=5)

    assert msg.audio == PCM
    assert msg.type == "audio_chunk"
    assert msg.model_dump()["audio"] == PCM  # python mode stays bytes


def test_audio_chunk_json_roundtrip_via_base64() -> None:
    msg = AudioChunkIn(audio=PCM, seq=2)

    dumped = msg.model_dump_json()
    assert base64.b64encode(PCM).decode("ascii") in dumped

    restored = AudioChunkIn.model_validate_json(dumped)
    assert restored.audio == PCM
    assert restored.seq == 2


def test_client_union_discriminates_audio_and_control() -> None:
    audio = _client_adapter.validate_python(
        {"type": "audio_chunk", "audio": base64.b64encode(PCM).decode("ascii")}
    )
    control = _client_adapter.validate_python({"type": "control", "action": "repeat"})

    assert isinstance(audio, AudioChunkIn)
    assert audio.audio == PCM
    assert isinstance(control, ControlIn)
    assert control.action == "repeat"


def test_tts_chunk_json_roundtrip() -> None:
    msg = TtsChunkOut(audio=PCM, seq=9)

    restored = TtsChunkOut.model_validate_json(msg.model_dump_json())

    assert restored.audio == PCM
    assert restored.seq == 9


def test_interviewer_text_defaults_final_true() -> None:
    msg = InterviewerTextOut(text="Tell me about a hard bug.")

    assert msg.final is True
    assert msg.model_dump()["type"] == "interviewer_text"


def test_state_update_embeds_latency() -> None:
    latency = TurnLatency(
        stt_finalize_ms=120, reasoning_ms=300, tts_first_byte_ms=180, total_ms=600
    )
    msg = StateUpdateOut(status="speaking", transcript="my answer", latency=latency)

    restored = StateUpdateOut.model_validate_json(msg.model_dump_json())

    assert restored.status == "speaking"
    assert restored.transcript == "my answer"
    assert restored.latency is not None
    assert restored.latency.total_ms == 600


def test_server_union_discriminates() -> None:
    parsed = _server_adapter.validate_python({"type": "state_update", "status": "listening"})

    assert isinstance(parsed, StateUpdateOut)
    assert parsed.status == "listening"
    assert parsed.latency is None


def test_turn_latency_defaults_zero() -> None:
    latency = TurnLatency()

    assert latency.model_dump() == {
        "stt_finalize_ms": 0.0,
        "reasoning_ms": 0.0,
        "tts_first_byte_ms": 0.0,
        "total_ms": 0.0,
    }
