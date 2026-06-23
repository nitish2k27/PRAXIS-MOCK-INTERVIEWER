"""Voice-activity detection adapter. The WS loop depends on `VADAdapter`, never on
silero-vad directly.

`SileroVAD` runs the silero model per frame (off-loop) for a speech probability and
tracks end-of-turn: once speech has started, `vad_silence_ms` of continuous silence ends
the turn. `FakeVAD` drives the same end-of-turn logic from a scripted probability stream.

State is per-turn, so unlike the stateless singletons, `get_vad()` returns a fresh
instance per call; the heavy silero model is cached module-level and shared.

Frames are 16-bit signed little-endian mono PCM. silero expects 512-sample frames at
16 kHz (~32 ms); the caller is responsible for framing the audio stream accordingly.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class VADFrame:
    """Per-frame VAD result."""

    speech_prob: float
    is_speech: bool
    end_of_turn: bool


def _frame_ms(frame: bytes, sample_rate: int) -> float:
    """Duration of a 16-bit mono PCM frame in milliseconds."""
    return (len(frame) // 2) / sample_rate * 1000.0


class _TurnState:
    """Silence-window end-of-turn tracker shared by the real and fake adapters."""

    def __init__(self, *, threshold: float, silence_ms: int) -> None:
        self._threshold = threshold
        self._silence_ms = silence_ms
        self._had_speech = False
        self._silence_acc_ms = 0.0

    def reset(self) -> None:
        self._had_speech = False
        self._silence_acc_ms = 0.0

    def update(self, speech_prob: float, frame_ms: float) -> VADFrame:
        is_speech = speech_prob >= self._threshold
        end_of_turn = False
        if is_speech:
            self._had_speech = True
            self._silence_acc_ms = 0.0
        elif self._had_speech:
            self._silence_acc_ms += frame_ms
            if self._silence_acc_ms >= self._silence_ms:
                end_of_turn = True
        return VADFrame(speech_prob=speech_prob, is_speech=is_speech, end_of_turn=end_of_turn)


class VADAdapter(Protocol):
    async def process(self, frame: bytes) -> VADFrame:
        """Process one PCM frame: return its speech probability, whether it is speech, and
        whether this frame completes the turn (silence window elapsed after speech)."""
        ...

    def reset(self) -> None:
        """Clear per-turn state before the next turn."""
        ...


_silero_model: object | None = None


def _load_silero() -> object:
    global _silero_model
    if _silero_model is None:
        from silero_vad import load_silero_vad

        _silero_model = load_silero_vad()
    return _silero_model


class SileroVAD:
    """silero-vad, with the model cached module-level and run off-loop.

    silero requires a fixed window — 512 samples at 16 kHz, 256 at 8 kHz — so incoming
    audio (which arrives in arbitrary frame sizes) is buffered and processed one window at
    a time; a sub-window remainder is held for the next frame. The per-frame result
    aggregates the windows: speech prob/flag from the last window, end-of-turn if any
    window in this frame crossed the silence threshold.
    """

    def __init__(
        self,
        *,
        threshold: float | None = None,
        silence_ms: int | None = None,
        sample_rate: int | None = None,
    ) -> None:
        from praxis.config import settings

        self._threshold = threshold if threshold is not None else settings.vad_threshold
        self._sample_rate = sample_rate or settings.audio_sample_rate
        self._window = 512 if self._sample_rate == 16000 else 256  # silero requirement
        self._buf = bytearray()
        self._state = _TurnState(
            threshold=self._threshold,
            silence_ms=silence_ms if silence_ms is not None else settings.vad_silence_ms,
        )

    async def process(self, frame: bytes) -> VADFrame:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self._process_sync, frame)

    def _process_sync(self, frame: bytes) -> VADFrame:
        self._buf.extend(frame)
        window_bytes = self._window * 2  # int16
        window_ms = self._window / self._sample_rate * 1000.0
        result = VADFrame(speech_prob=0.0, is_speech=False, end_of_turn=False)
        end_of_turn = False
        while len(self._buf) >= window_bytes:
            window = bytes(self._buf[:window_bytes])
            del self._buf[:window_bytes]
            result = self._state.update(self._speech_prob(window), window_ms)
            end_of_turn = end_of_turn or result.end_of_turn
        if end_of_turn and not result.end_of_turn:
            result = VADFrame(
                speech_prob=result.speech_prob, is_speech=result.is_speech, end_of_turn=True
            )
        return result

    def _speech_prob(self, window: bytes) -> float:
        import numpy as np
        import torch

        model = _load_silero()
        samples = np.frombuffer(window, dtype=np.int16).astype(np.float32) / 32768.0
        tensor = torch.from_numpy(samples)
        return float(model(tensor, self._sample_rate).item())  # type: ignore[operator]

    def reset(self) -> None:
        self._buf.clear()
        self._state.reset()


class FakeVAD:
    """Deterministic VAD for tests.

    Returns scripted speech probabilities in order (falling back to 0.0) and runs the real
    end-of-turn silence logic, so turn-taking is genuinely exercised. Each frame's duration
    is derived from its byte length and `sample_rate`.
    """

    def __init__(
        self,
        probs: list[float] | None = None,
        *,
        threshold: float | None = None,
        silence_ms: int | None = None,
        sample_rate: int | None = None,
    ) -> None:
        from praxis.config import settings

        self._probs: deque[float] = deque(probs or [])
        self._sample_rate = sample_rate or settings.audio_sample_rate
        self._state = _TurnState(
            threshold=threshold if threshold is not None else settings.vad_threshold,
            silence_ms=silence_ms if silence_ms is not None else settings.vad_silence_ms,
        )
        self.calls: list[dict[str, object]] = []

    async def process(self, frame: bytes) -> VADFrame:
        prob = self._probs.popleft() if self._probs else 0.0
        self.calls.append({"bytes": len(frame), "prob": prob})
        return self._state.update(prob, _frame_ms(frame, self._sample_rate))

    def reset(self) -> None:
        self._state.reset()


def get_vad() -> VADAdapter:
    """Per-session VAD: a fresh instance each call because end-of-turn state is per-turn.
    The silero model itself is cached module-level and shared across instances."""
    return SileroVAD()
