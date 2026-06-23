"""Tests for the VAD adapter via the deterministic FakeVAD.

Frames are sized so each is exactly 100 ms at 16 kHz (1600 samples × 2 bytes), making the
silence-window arithmetic explicit.
"""

from __future__ import annotations

from praxis.voice.vad import FakeVAD, SileroVAD

SAMPLE_RATE = 16000
FRAME_100MS = b"\x00\x00" * 1600  # 1600 samples = 100 ms at 16 kHz


async def test_speech_frame_is_marked_speech() -> None:
    vad = FakeVAD([0.9], threshold=0.5, silence_ms=700, sample_rate=SAMPLE_RATE)

    result = await vad.process(FRAME_100MS)

    assert result.is_speech is True
    assert result.end_of_turn is False
    assert result.speech_prob == 0.9


async def test_end_of_turn_after_silence_window() -> None:
    # 1 speech frame, then 7 silence frames of 100 ms => 700 ms of silence.
    probs = [0.9] + [0.1] * 7
    vad = FakeVAD(probs, threshold=0.5, silence_ms=700, sample_rate=SAMPLE_RATE)

    results = [await vad.process(FRAME_100MS) for _ in probs]

    # End-of-turn only fires on the frame that crosses the 700 ms threshold (the last one).
    assert [r.end_of_turn for r in results] == [False] * 7 + [True]


async def test_no_end_of_turn_without_prior_speech() -> None:
    # Pure silence should never end a turn that never started.
    vad = FakeVAD([0.0] * 10, threshold=0.5, silence_ms=700, sample_rate=SAMPLE_RATE)

    results = [await vad.process(FRAME_100MS) for _ in range(10)]

    assert all(r.end_of_turn is False for r in results)
    assert all(r.is_speech is False for r in results)


async def test_reset_clears_turn_state() -> None:
    vad = FakeVAD([0.9, 0.1, 0.1], threshold=0.5, silence_ms=200, sample_rate=SAMPLE_RATE)

    await vad.process(FRAME_100MS)  # speech
    vad.reset()
    # After reset there has been no speech, so silence cannot end a turn.
    r2 = await vad.process(FRAME_100MS)
    r3 = await vad.process(FRAME_100MS)

    assert r2.end_of_turn is False
    assert r3.end_of_turn is False


async def test_probs_fall_back_to_silence_when_exhausted() -> None:
    vad = FakeVAD([0.9], threshold=0.5, silence_ms=100, sample_rate=SAMPLE_RATE)

    await vad.process(FRAME_100MS)  # speech (prob 0.9)
    # Queue exhausted -> prob 0.0 -> 100 ms silence -> end of turn.
    result = await vad.process(FRAME_100MS)

    assert result.speech_prob == 0.0
    assert result.end_of_turn is True


async def test_silero_buffers_arbitrary_frames_into_512_windows() -> None:
    # Real browser frames are not 512-aligned (silero requires exactly 512 @ 16 kHz).
    # SileroVAD must buffer and window them instead of passing them through raw.
    vad = SileroVAD(threshold=0.5, silence_ms=10_000, sample_rate=16000)
    windows: list[int] = []
    vad._speech_prob = lambda window: (windows.append(len(window)), 0.9)[1]  # type: ignore[method-assign]

    # 1365 samples (like 4096 @ 48 kHz downsampled) -> 2 full 512 windows, remainder 341.
    await vad.process(b"\x00\x00" * 1365)
    assert len(windows) == 2

    # Next frame of 200 samples: 341 + 200 = 541 -> one more window, remainder 29.
    await vad.process(b"\x00\x00" * 200)
    assert len(windows) == 3
    assert all(n == 512 * 2 for n in windows)  # every window is exactly 512 int16 samples
