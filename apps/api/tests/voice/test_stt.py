"""Tests for the STT adapter via the deterministic FakeSTT."""

from __future__ import annotations

from praxis.voice.stt import FakeSTT


async def test_final_pops_queued_transcript() -> None:
    stt = FakeSTT(["hello there", "second turn"])

    first = await stt.transcribe(b"\x00\x00", is_final=True)
    second = await stt.transcribe(b"\x00\x00", is_final=True)

    assert (first.text, first.is_final) == ("hello there", True)
    assert (second.text, second.is_final) == ("second turn", True)


async def test_final_falls_back_to_default_when_queue_empty() -> None:
    stt = FakeSTT(default="nothing queued")

    result = await stt.transcribe(b"\x01\x02", is_final=True)

    assert result.text == "nothing queued"
    assert result.is_final is True


async def test_partial_returns_first_word_without_consuming_queue() -> None:
    stt = FakeSTT(["hello there world"])

    partial = await stt.transcribe(b"\x00\x00", is_final=False)
    final = await stt.transcribe(b"\x00\x00", is_final=True)

    assert partial.text == "hello"
    assert partial.is_final is False
    # The partial did not consume the queued transcript.
    assert final.text == "hello there world"


async def test_empty_audio_returns_empty_transcript() -> None:
    stt = FakeSTT(["unused"])

    result = await stt.transcribe(b"", is_final=True)

    assert result.text == ""
    assert result.is_final is True


async def test_calls_are_recorded() -> None:
    stt = FakeSTT(["x"])

    await stt.transcribe(b"\x00\x00\x00\x00", is_final=False)
    await stt.transcribe(b"\x00\x00", is_final=True)

    assert stt.calls == [
        {"bytes": 4, "is_final": False},
        {"bytes": 2, "is_final": True},
    ]
