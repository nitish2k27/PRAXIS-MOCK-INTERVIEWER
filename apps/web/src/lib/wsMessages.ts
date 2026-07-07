// Typed WebSocket protocol mirroring the backend (apps/api praxis/schemas/ws.py, docs/01 §10).
// One shared module so every component speaks the same message shapes.

export type TurnLatency = {
  stt_finalize_ms: number;
  reasoning_ms: number;
  tts_first_byte_ms: number;
  total_ms: number;
};

// --- client → server ---

export type AudioChunkMsg = {
  type: "audio_chunk";
  audio: string; // base64-encoded 16-bit mono PCM at 16 kHz
  seq: number;
};

export type ControlAction = "pause" | "resume" | "skip" | "repeat";

export type ControlMsg = {
  type: "control";
  action: ControlAction;
};

export type ClientMessage = AudioChunkMsg | ControlMsg;

// --- server → client ---

export type SessionStatus = "idle" | "listening" | "thinking" | "speaking";

export type TtsChunkMsg = {
  type: "tts_chunk";
  audio: string; // base64-encoded 16-bit mono PCM at 22.05 kHz
  seq: number;
};

export type InterviewerTextMsg = {
  type: "interviewer_text";
  text: string;
  final: boolean;
};

export type RubricScores = {
  dimensions: Record<string, number>;
  overall: number;
  critique: string;
};

export type RoundTransitionMsg = {
  type: "round_transition";
  round_type: string;
  round_label: string;
  round_index: number; // 0-based index into the round plan
  total_rounds: number;
  intro: string;
};

export type StateUpdateMsg = {
  type: "state_update";
  status: SessionStatus;
  transcript: string | null;
  latency: TurnLatency | null;
  // Interview/round signals.
  intent: string | null;
  scores: RubricScores | null;
  round_complete: boolean;
  round_score: number | null;
  // Multi-round controller signals (Phase 4). `round_index`/`total_rounds` drive the
  // "Round X of N" bar; `session_complete` is the terminal signal (all planned rounds done).
  round_type: string | null;
  round_index: number | null;
  total_rounds: number | null;
  session_complete: boolean;
};

export type ServerMessage =
  | TtsChunkMsg
  | InterviewerTextMsg
  | StateUpdateMsg
  | RoundTransitionMsg;
