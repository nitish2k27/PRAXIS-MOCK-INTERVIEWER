import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import type { Me } from "../lib/api";
import type { TurnLatency, VoiceStatus } from "../lib/voiceClient";
import { sessionWsUrl, VoiceClient } from "../lib/voiceClient";

const STATUS_LABEL: Record<VoiceStatus, string> = {
  idle: "Idle",
  connecting: "Connecting…",
  listening: "Listening",
  thinking: "Thinking…",
  speaking: "Speaking",
  error: "Error",
};

const LATENCY_ROWS: { key: keyof TurnLatency; label: string }[] = [
  { key: "stt_finalize_ms", label: "STT finalize" },
  { key: "reasoning_ms", label: "Reasoning" },
  { key: "tts_first_byte_ms", label: "TTS first byte" },
  { key: "total_ms", label: "Total" },
];

export default function VoiceTest({ user }: { user: Me }) {
  const [status, setStatus] = useState<VoiceStatus>("idle");
  const [latency, setLatency] = useState<TurnLatency | null>(null);
  const [interviewer, setInterviewer] = useState("");
  const [error, setError] = useState<string | null>(null);
  const clientRef = useRef<VoiceClient | null>(null);

  useEffect(() => () => clientRef.current?.stop(), []);

  const start = async () => {
    setError(null);
    const client = new VoiceClient(sessionWsUrl(), {
      onStatus: setStatus,
      onLatency: setLatency,
      onInterviewerText: setInterviewer,
      onError: (m) => {
        setError(m);
        setStatus("error");
      },
    });
    clientRef.current = client;
    try {
      await client.start();
    } catch (e) {
      setError(String(e));
      setStatus("error");
    }
  };

  const stop = () => {
    clientRef.current?.stop();
    clientRef.current = null;
    setStatus("idle");
  };

  const active = status !== "idle" && status !== "error";

  return (
    <main className="min-h-screen bg-slate-50">
      <header className="border-b bg-white">
        <div className="max-w-2xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="font-semibold">Praxis · Voice test</div>
          <div className="flex items-center gap-3 text-sm">
            <span className="text-slate-600">{user.email}</span>
            <Link
              to="/"
              className="px-3 py-1 rounded border hover:bg-slate-100"
            >
              Back
            </Link>
          </div>
        </div>
      </header>

      <div className="max-w-2xl mx-auto px-6 py-8">
        <div className="flex items-center gap-3 mb-6">
          <button
            className="px-4 py-2 rounded bg-slate-900 text-white disabled:opacity-50 hover:bg-slate-800"
            disabled={active}
            onClick={start}
          >
            Start
          </button>
          <button
            className="px-4 py-2 rounded border disabled:opacity-50 hover:bg-slate-100"
            disabled={!active}
            onClick={stop}
          >
            Stop
          </button>
          <span className="text-sm text-slate-600">
            Status: <span className="font-medium">{STATUS_LABEL[status]}</span>
          </span>
        </div>

        {error && <div className="mb-4 text-red-600 text-sm">{error}</div>}

        <section className="mb-6">
          <h2 className="text-sm font-medium mb-2">Interviewer</h2>
          <div className="min-h-[3rem] rounded border bg-white p-3 text-slate-700">
            {interviewer || <span className="text-slate-400">—</span>}
          </div>
        </section>

        <section>
          <h2 className="text-sm font-medium mb-2">Last turn latency</h2>
          {latency ? (
            <table className="w-full text-sm">
              <tbody>
                {LATENCY_ROWS.map((row) => (
                  <tr key={row.key} className="border-b last:border-0">
                    <td className="py-1 text-slate-600">{row.label}</td>
                    <td className="py-1 text-right tabular-nums">
                      {Math.round(latency[row.key])} ms
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <div className="text-slate-400 text-sm">No turns yet.</div>
          )}
        </section>
      </div>
    </main>
  );
}
