// Browser voice client: streams mic PCM to the session WebSocket, plays back interviewer
// audio, and stops playback the instant the candidate starts speaking (client-side
// barge-in). All browser I/O lives here so React components stay presentational.

import {
  base64ToInt16,
  downsample,
  floatToInt16,
  int16ToBase64,
  int16ToFloat,
  rms,
} from "./audio";
import type {
  ControlAction,
  RoundTransitionMsg,
  RubricScores,
  ServerMessage,
  TurnLatency,
} from "./wsMessages";

const TARGET_SAMPLE_RATE = 16000; // backend audio_sample_rate
const TTS_SAMPLE_RATE = 22050; // backend tts_sample_rate
const BARGEIN_RMS_THRESHOLD = 0.02; // local energy above which we treat input as speech
const FRAME_SIZE = 4096; // ScriptProcessor buffer (samples)

const WS_BASE = import.meta.env.VITE_WS_URL ?? "ws://localhost:8000";

export function sessionWsUrl(sessionId: string): string {
  return `${WS_BASE}/ws/session?session_id=${encodeURIComponent(sessionId)}`;
}

export type VoiceStatus =
  | "idle"
  | "connecting"
  | "listening"
  | "thinking"
  | "speaking"
  | "error";

export type { TurnLatency, RubricScores };

// The live round the "Round X of N" bar renders (Phase 4).
export type RoundInfo = {
  roundType: string;
  roundIndex: number; // 0-based
  totalRounds: number;
};

export interface VoiceClientCallbacks {
  onStatus?: (status: VoiceStatus) => void;
  onLatency?: (latency: TurnLatency) => void;
  onInterviewerText?: (text: string) => void;
  onTranscript?: (text: string) => void;
  onScores?: (scores: RubricScores) => void;
  onRound?: (info: RoundInfo) => void;
  onRoundTransition?: (transition: RoundTransitionMsg) => void;
  onSessionComplete?: (roundScore: number | null) => void;
  onError?: (message: string) => void;
}

export class VoiceClient {
  private ws: WebSocket | null = null;
  private ctx: AudioContext | null = null;
  private source: MediaStreamAudioSourceNode | null = null;
  private processor: ScriptProcessorNode | null = null;
  private stream: MediaStream | null = null;
  private seq = 0;
  private playhead = 0;
  private playing: AudioBufferSourceNode[] = [];
  private speaking = false;

  constructor(
    private readonly url: string,
    private readonly cb: VoiceClientCallbacks = {},
  ) {}

  async start(): Promise<void> {
    this.cb.onStatus?.("connecting");
    this.stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    this.ctx = new AudioContext();
    this.source = this.ctx.createMediaStreamSource(this.stream);
    this.processor = this.ctx.createScriptProcessor(FRAME_SIZE, 1, 1);
    this.processor.onaudioprocess = (e) =>
      this.onFrame(e.inputBuffer.getChannelData(0));
    this.source.connect(this.processor);
    this.processor.connect(this.ctx.destination);

    this.ws = new WebSocket(this.url);
    this.ws.onmessage = (e) => this.onMessage(e);
    this.ws.onerror = () => this.cb.onError?.("WebSocket error");
    this.ws.onclose = () => this.cb.onStatus?.("idle");
  }

  sendControl(action: ControlAction): void {
    if (this.ws?.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ type: "control", action }));
    }
  }

  stop(): void {
    this.stopPlayback();
    this.processor?.disconnect();
    this.source?.disconnect();
    this.stream?.getTracks().forEach((t) => t.stop());
    this.ws?.close();
    void this.ctx?.close();
    this.ws = null;
    this.ctx = null;
    this.processor = null;
    this.source = null;
    this.stream = null;
    this.cb.onStatus?.("idle");
  }

  private onFrame(samples: Float32Array): void {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN || !this.ctx) return;
    // Client-side barge-in: local speech while the interviewer talks cuts playback.
    if (this.speaking && rms(samples) > BARGEIN_RMS_THRESHOLD) {
      this.stopPlayback();
    }
    const pcm = floatToInt16(
      downsample(samples, this.ctx.sampleRate, TARGET_SAMPLE_RATE),
    );
    this.ws.send(
      JSON.stringify({
        type: "audio_chunk",
        audio: int16ToBase64(pcm),
        seq: this.seq++,
      }),
    );
  }

  private onMessage(e: MessageEvent): void {
    if (typeof e.data !== "string") return;
    let msg: ServerMessage;
    try {
      msg = JSON.parse(e.data) as ServerMessage;
    } catch {
      return; // ignore malformed frames
    }
    switch (msg.type) {
      case "tts_chunk":
        this.enqueue(msg.audio);
        break;
      case "interviewer_text":
        this.cb.onInterviewerText?.(msg.text);
        break;
      case "round_transition":
        this.cb.onRoundTransition?.(msg);
        break;
      case "state_update":
        this.speaking = msg.status === "speaking";
        this.cb.onStatus?.(msg.status);
        if (msg.latency) this.cb.onLatency?.(msg.latency);
        if (msg.transcript) this.cb.onTranscript?.(msg.transcript);
        if (msg.scores) this.cb.onScores?.(msg.scores);
        if (
          msg.round_type !== null &&
          msg.round_index !== null &&
          msg.total_rounds !== null
        ) {
          this.cb.onRound?.({
            roundType: msg.round_type,
            roundIndex: msg.round_index,
            totalRounds: msg.total_rounds,
          });
        }
        // Completion is the whole session finishing (all planned rounds), not a single round.
        if (msg.session_complete) this.cb.onSessionComplete?.(msg.round_score);
        break;
    }
  }

  private enqueue(b64: string): void {
    if (!this.ctx) return;
    const floats = int16ToFloat(base64ToInt16(b64));
    if (floats.length === 0) return;
    const buffer = this.ctx.createBuffer(1, floats.length, TTS_SAMPLE_RATE);
    buffer.getChannelData(0).set(floats);
    const node = this.ctx.createBufferSource();
    node.buffer = buffer;
    node.connect(this.ctx.destination);
    const startAt = Math.max(this.ctx.currentTime, this.playhead);
    node.onended = () => {
      this.playing = this.playing.filter((n) => n !== node);
    };
    node.start(startAt);
    this.playhead = startAt + buffer.duration;
    this.playing.push(node);
  }

  private stopPlayback(): void {
    for (const node of this.playing) {
      try {
        node.stop();
      } catch {
        // already stopped; nothing to do
      }
    }
    this.playing = [];
    this.playhead = this.ctx?.currentTime ?? 0;
  }
}
