"""Typed application configuration. All model names, thresholds, weights live here."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    # API
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    environment: str = "dev"

    # Database (async URL)
    database_url: str = "postgresql+asyncpg://praxis:praxis_dev@localhost:5432/praxis"

    # Redis (Phase 2+ live session state; declared now so config is stable)
    redis_url: str = "redis://localhost:6379/0"

    # Auth — JWT
    jwt_secret: str = "change-me-in-prod"
    jwt_alg: str = "HS256"
    access_token_ttl_min: int = 15
    refresh_token_ttl_days: int = 14

    # Auth — Google OIDC
    google_client_id: str = ""
    google_client_secret: str = ""
    oauth_redirect_url: str = "http://localhost:8000/auth/google/callback"

    # Web app
    web_base_url: str = "http://localhost:5173"

    # Cookies
    cookie_secure: bool = False
    cookie_domain: str | None = None
    cookie_samesite: str = "lax"

    # Session middleware (Authlib OAuth state in a signed cookie)
    session_secret: str = "session-secret-change-me"

    # Storage (R2 / S3 in prod; local disk in dev/tests)
    storage_backend: str = "local"
    storage_local_dir: str = "./uploads"
    s3_endpoint_url: str | None = None
    s3_region: str = "auto"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    s3_bucket: str = "praxis"
    s3_public_base_url: str | None = None

    # AI providers (Phase 1+)
    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    embedding_model: str = "BAAI/bge-small-en-v1.5"

    # Screening — fit score (Phase 1). fit = w_dense·cosine + w_coverage·LLM-coverage.
    fit_w_dense: float = 0.4
    fit_w_coverage: float = 0.6
    fit_proceed_threshold: float = 0.6

    # Screening — competency map weighting (Phase 1)
    competency_match_threshold: float = 0.6
    competency_must_have_weight: float = 1.0
    competency_required_weight: float = 0.6

    # Screening — company archetype resolution (Phase 1)
    default_company_archetype: str = "faang-structured"

    # Chroma (Phase 1+)
    chroma_host: str = "localhost"
    chroma_port: int = 8001

    # Voice — STT (faster-whisper, local). Phase 2.
    stt_model_size: str = "small"
    stt_device: str = "cpu"
    stt_compute_type: str = "int8"

    # Voice — VAD (silero-vad, local). end-of-turn = speech prob below threshold for
    # vad_silence_ms continuous milliseconds. Phase 2.
    vad_threshold: float = 0.5
    vad_silence_ms: int = 700

    # Voice — TTS (Piper, local default). Phase 2.
    tts_voice_path: str = ""

    # Voice — audio I/O sample rates (Hz). Phase 2.
    audio_sample_rate: int = 16000
    tts_sample_rate: int = 22050

    # Voice — barge-in: detected speech cancels in-flight TTS within this window. Phase 2.
    bargein_cancel_ms: int = 150

    # Voice — per-turn latency budget (end-of-utterance → start of interviewer speech).
    # NFR-1: target ≤ 1.2 s, hard ceiling 2 s. Phase 2.
    latency_target_ms: int = 1200
    latency_ceiling_ms: int = 2000

    # Scoring (Phase 6)
    lora_scorer_url: str = "http://localhost:9000"

    # CORS
    cors_allowed_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])


settings = Settings()
