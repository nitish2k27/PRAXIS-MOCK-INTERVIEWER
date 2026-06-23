"""Tests for the TTS adapter via the deterministic FakeTTS."""

from __future__ import annotations

from praxis.voice.tts import FakeTTS


async def _collect(adapter: FakeTTS, text: str) -> list[bytes]:
    return [chunk async for chunk in adapter.synthesize(text)]


async def test_chunks_reassemble_to_text() -> None:
    tts = FakeTTS(chunk_size=4)

    chunks = await _collect(tts, "hello world")

    assert b"".join(chunks) == b"hello world"


async def test_streams_in_multiple_chunks() -> None:
    tts = FakeTTS(chunk_size=4)

    chunks = await _collect(tts, "hello world")  # 11 bytes / 4 -> 3 chunks

    assert len(chunks) == 3
    assert all(len(c) <= 4 for c in chunks)


async def test_empty_text_yields_nothing() -> None:
    tts = FakeTTS()

    chunks = await _collect(tts, "")

    assert chunks == []


async def test_calls_are_recorded() -> None:
    tts = FakeTTS()

    await _collect(tts, "first")
    await _collect(tts, "second")

    assert tts.calls == ["first", "second"]
