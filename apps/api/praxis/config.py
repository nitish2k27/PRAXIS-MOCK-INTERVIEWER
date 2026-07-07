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

    # Chroma (Phase 1+). Phase 3 uses a persistent local client for the retrieval corpora.
    chroma_host: str = "localhost"
    chroma_port: int = 8001
    chroma_persist_dir: str = "./chroma"
    chroma_collection_hr_questions: str = "hr_questions"
    chroma_collection_company_styles: str = "company_styles"
    chroma_collection_concept_refs: str = "concept_refs"
    # System-design round corpora (Phase 4): scenarios to pose + grounding refs per dimension.
    chroma_collection_design_scenarios: str = "design_scenarios"
    chroma_collection_design_patterns: str = "design_patterns"

    # Retrieval — hybrid search + rerank (Phase 3). Dense (bge + Chroma) and sparse (BM25)
    # candidate lists are fused with Reciprocal Rank Fusion, then reranked. No magic numbers
    # in the retriever: every knob lives here.
    retrieval_n_dense: int = 10
    retrieval_n_sparse: int = 10
    retrieval_n_rerank: int = 5
    hybrid_rrf_k: int = 60
    rerank_enabled: bool = True
    reranker_model: str = "BAAI/bge-reranker-base"

    # Interview loop — per-round LangGraph controls (Phase 3, HR round).
    max_questions_per_round: int = 6
    probe_depth_max: int = 2
    round_advance_threshold: float = 0.55  # mean score below this keeps probing/asking
    time_budget_min: int = 20

    # Round controller — top-level multi-round funnel (Phase 4). The round plan is the
    # canonical `round_order` intersected with the profile's rounds and `enabled_rounds`;
    # `round_gate_threshold` is the round score at/above which the controller advances (below
    # it early-exits to the final report). All sequencing/gating lives in conditional edges.
    round_order: list[str] = Field(default_factory=lambda: ["coding", "system_design", "hr"])
    enabled_rounds: list[str] = Field(default_factory=lambda: ["system_design", "hr"])
    round_gate_threshold: float = 0.4

    # Scoring backend selector (Phase 3 = "prompted"; Phase 6 swaps to "lora").
    scorer_backend: str = "prompted"

    # Report — overall band thresholds on the round score (Phase 3). Deterministic labels;
    # the LLM only writes the narrative.
    report_band_strong: float = 0.75
    report_band_lean: float = 0.55
    report_band_borderline: float = 0.4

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
