"""Speech-to-text adapter. The WS loop depends on `STTAdapter`, never on faster-whisper.

`FasterWhisperSTT` wraps a local faster-whisper model; its blocking transcription runs in
an executor so the event loop is never blocked. `FakeSTT` returns deterministic
transcripts without loading any model. Audio is 16-bit signed little-endian mono PCM at
`settings.audio_sample_rate`.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Transcript:
    """A transcription result.

    `is_final` marks the authoritative end-of-turn transcript; otherwise it is an interim
    partial produced while the candidate is still speaking.
    """

    text: str
    is_final: bool


class STTAdapter(Protocol):
    async def transcribe(self, audio: bytes, *, is_final: bool = False) -> Transcript:
        """Transcribe the accumulated PCM audio for the current turn.

        Called repeatedly with a growing buffer for streaming partials
        (`is_final=False`), and once at end-of-turn (`is_final=True`) for the final
        transcript.
        """
        ...


class FasterWhisperSTT:
    """faster-whisper, loaded lazily and run off-loop."""

    def __init__(
        self,
        *,
        model_size: str | None = None,
        device: str | None = None,
        compute_type: str | None = None,
        sample_rate: int | None = None,
    ) -> None:
        from praxis.config import settings

        self._model_size = model_size or settings.stt_model_size
        self._device = device or settings.stt_device
        self._compute_type = compute_type or settings.stt_compute_type
        self._sample_rate = sample_rate or settings.audio_sample_rate
        self._model: object | None = None

    def _load(self) -> object:
        if self._model is None:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(
                self._model_size, device=self._device, compute_type=self._compute_type
            )
        return self._model

    async def transcribe(self, audio: bytes, *, is_final: bool = False) -> Transcript:
        if not audio:
            return Transcript(text="", is_final=is_final)
        loop = asyncio.get_running_loop()
        text = await loop.run_in_executor(None, self._transcribe, audio)
        return Transcript(text=text, is_final=is_final)

    def _transcribe(self, audio: bytes) -> str:
        import numpy as np

        model = self._load()
        samples = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _ = model.transcribe(samples, language="en")  # type: ignore[attr-defined]
        return " ".join(segment.text.strip() for segment in segments).strip()


class FakeSTT:
    """Deterministic STT for tests.

    Final transcripts are popped from a queue (falling back to `default`); partials
    return the first word of the upcoming final transcript so streaming behaviour is
    exercised without any model.
    """

    def __init__(
        self, transcripts: list[str] | None = None, *, default: str = "fake transcript"
    ) -> None:
        self._transcripts: deque[str] = deque(transcripts or [])
        self._default = default
        self.calls: list[dict[str, object]] = []

    async def transcribe(self, audio: bytes, *, is_final: bool = False) -> Transcript:
        self.calls.append({"bytes": len(audio), "is_final": is_final})
        if not audio:
            return Transcript(text="", is_final=is_final)
        upcoming = self._transcripts[0] if self._transcripts else self._default
        if is_final:
            if self._transcripts:
                upcoming = self._transcripts.popleft()
            return Transcript(text=upcoming, is_final=True)
        words = upcoming.split()
        return Transcript(text=words[0] if words else "", is_final=False)


_stt: STTAdapter | None = None


def get_stt() -> STTAdapter:
    """FastAPI dependency. Tests override via `app.dependency_overrides`."""
    global _stt
    if _stt is None:
        _stt = FasterWhisperSTT()
    return _stt
