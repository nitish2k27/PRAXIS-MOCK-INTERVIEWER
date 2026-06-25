"""Text-to-speech adapter. The WS loop depends on `TTSAdapter`, never on Piper directly.

`PiperTTS` streams raw PCM audio chunks from a local Piper voice; each blocking synthesis
step is offloaded so the first chunk arrives fast and the event loop stays free. `FakeTTS`
yields deterministic chunks without any model. ElevenLabs can be added later as another
`TTSAdapter` (a config-flag swap) without touching callers.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from typing import Any, Protocol


class TTSError(RuntimeError):
    """Raised when TTS cannot be performed (e.g. no voice configured)."""


class TTSAdapter(Protocol):
    def synthesize(self, text: str) -> AsyncIterator[bytes]:
        """Yield PCM audio chunks for `text` as they are produced (first chunk fast)."""
        ...


def _next_chunk(stream: Iterator[Any]) -> bytes | None:
    # piper-tts 1.4.x: synthesize() yields AudioChunk; raw PCM is on `audio_int16_bytes`.
    chunk = next(stream, None)
    if chunk is None:
        return None
    return bytes(chunk.audio_int16_bytes)


class PiperTTS:
    """Piper voice, loaded lazily and streamed off-loop one chunk at a time."""

    def __init__(self, *, voice_path: str | None = None) -> None:
        from praxis.config import settings

        self._voice_path = voice_path if voice_path is not None else settings.tts_voice_path
        self._voice: object | None = None

    def _load(self) -> object:
        if self._voice is None:
            if not self._voice_path:
                raise TTSError("Piper voice path is not configured (tts_voice_path)")
            from piper import PiperVoice

            self._voice = PiperVoice.load(self._voice_path)
        return self._voice

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        if not text:
            return
        loop = asyncio.get_running_loop()
        stream = await loop.run_in_executor(None, self._start, text)
        while True:
            chunk = await loop.run_in_executor(None, _next_chunk, stream)
            if chunk is None:
                break
            yield chunk

    def _start(self, text: str) -> Iterator[Any]:
        voice = self._load()
        return iter(voice.synthesize(text))  # type: ignore[attr-defined]


class FakeTTS:
    """Deterministic TTS for tests.

    Emits `text` as UTF-8 bytes split into fixed-size chunks (a stand-in for PCM) so the
    streaming behaviour is testable without audio.
    """

    def __init__(self, *, chunk_size: int = 4) -> None:
        self._chunk_size = chunk_size
        self.calls: list[str] = []

    async def synthesize(self, text: str) -> AsyncIterator[bytes]:
        self.calls.append(text)
        data = text.encode()
        for start in range(0, len(data), self._chunk_size):
            yield data[start : start + self._chunk_size]


_tts: TTSAdapter | None = None


def get_tts() -> TTSAdapter:
    """FastAPI dependency. Tests override via `app.dependency_overrides`."""
    global _tts
    if _tts is None:
        _tts = PiperTTS()
    return _tts
