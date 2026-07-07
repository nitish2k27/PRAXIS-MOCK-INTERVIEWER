import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import type { Me } from "../lib/api";
import type { RoundInfo, RubricScores, VoiceStatus } from "../lib/voiceClient";
import { sessionWsUrl, VoiceClient } from "../lib/voiceClient";
import type { RoundTransitionMsg } from "../lib/wsMessages";

const STATUS_LABEL: Record<VoiceStatus, string> = {
  idle: "Idle",
  connecting: "Connecting…",
  listening: "Listening",
  thinking: "Thinking…",
  speaking: "Speaking",
  error: "Error",
};

const STATUS_DOT: Record<VoiceStatus, string> = {
  idle: "bg-slate-300",
  connecting: "bg-amber-400",
  listening: "bg-green-500",
  thinking: "bg-amber-500",
  speaking: "bg-blue-500",
  error: "bg-red-500",
};

type Entry = { speaker: "interviewer" | "candidate"; text: string };

export default function Interview({ user }: { user: Me }) {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const [status, setStatus] = useState<VoiceStatus>("idle");
  const [transcript, setTranscript] = useState<Entry[]>([]);
  const [scores, setScores] = useState<RubricScores | null>(null);
  const [complete, setComplete] = useState(false);
  const [round, setRound] = useState<RoundInfo | null>(null);
  const [transition, setTransition] = useState<RoundTransitionMsg | null>(null);
  const [error, setError] = useState<string | null>(null);
  const clientRef = useRef<VoiceClient | null>(null);

  useEffect(() => () => clientRef.current?.stop(), []);

  const start = async () => {
    setError(null);
    setTranscript([]);
    setComplete(false);
    setRound(null);
    setTransition(null);
    const client = new VoiceClient(sessionWsUrl(id), {
      onStatus: setStatus,
      onInterviewerText: (text) =>
        setTranscript((t) => [...t, { speaker: "interviewer", text }]),
      onTranscript: (text) =>
        setTranscript((t) => [...t, { speaker: "candidate", text }]),
      onScores: setScores,
      onRound: setRound,
      onRoundTransition: (t) => {
        setTransition(t);
        setRound({
          roundType: t.round_type,
          roundIndex: t.round_index,
          totalRounds: t.total_rounds,
        });
      },
      onSessionComplete: () => {
        setComplete(true);
        qc.invalidateQueries({ queryKey: ["report", id] });
        qc.invalidateQueries({ queryKey: ["session", id] });
        qc.invalidateQueries({ queryKey: ["sessions"] });
      },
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
  const roundLabel = transition?.round_label ?? round?.roundType ?? null;

  return (
    <main className="min-h-screen bg-slate-50">
      <header className="border-b bg-white">
        <div className="max-w-2xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <span className="font-semibold">Praxis · Interview</span>
            {round && (
              <span
                className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-600"
                data-testid="round-bar"
              >
                Round {round.roundIndex + 1} of {round.totalRounds}
                {roundLabel ? ` · ${roundLabel}` : ""}
              </span>
            )}
          </div>
          <div className="flex items-center gap-3 text-sm">
            <span className="text-slate-600">{user.email}</span>
            <Link
              to={`/sessions/${id}`}
              className="px-3 py-1 rounded border hover:bg-slate-100"
            >
              Session
            </Link>
          </div>
        </div>
      </header>

      <div className="max-w-2xl mx-auto px-6 py-8">
        <div className="flex items-center gap-3 mb-6">
          <button
            className="px-4 py-2 rounded bg-slate-900 text-white disabled:opacity-50 hover:bg-slate-800"
            disabled={active || complete}
            onClick={start}
          >
            Start interview
          </button>
          <button
            className="px-4 py-2 rounded border disabled:opacity-50 hover:bg-slate-100"
            disabled={!active}
            onClick={stop}
          >
            End
          </button>
          <span className="flex items-center gap-2 text-sm text-slate-600">
            <span
              className={`h-2.5 w-2.5 rounded-full ${STATUS_DOT[status]}`}
            />
            {STATUS_LABEL[status]}
          </span>
        </div>

        {error && <div className="mb-4 text-red-600 text-sm">{error}</div>}

        {transition && !complete && (
          <div
            className="mb-6 rounded border border-blue-200 bg-blue-50 p-4 text-sm text-blue-900"
            data-testid="round-transition"
          >
            <span className="font-medium">
              Round {transition.round_index + 1} of {transition.total_rounds}:{" "}
              {transition.round_label}
            </span>
            {transition.intro && <span> — {transition.intro}</span>}
          </div>
        )}

        {complete && (
          <div
            className="mb-6 rounded border border-green-200 bg-green-50 p-4 text-sm"
            data-testid="session-complete"
          >
            Interview complete.{" "}
            <Link
              to={`/sessions/${id}`}
              className="font-medium text-green-800 underline"
            >
              View report
            </Link>
          </div>
        )}

        <section className="mb-6">
          <h2 className="text-sm font-medium mb-2">Conversation</h2>
          <div className="space-y-3 rounded border bg-white p-4 min-h-[8rem]">
            {transcript.length === 0 ? (
              <span className="text-slate-400 text-sm">
                Press “Start interview” and allow microphone access.
              </span>
            ) : (
              transcript.map((e, i) => (
                <div key={i} className="text-sm">
                  <span
                    className={
                      e.speaker === "interviewer"
                        ? "font-medium text-slate-900"
                        : "font-medium text-blue-700"
                    }
                  >
                    {e.speaker === "interviewer" ? "Interviewer" : "You"}:
                  </span>{" "}
                  <span className="text-slate-700">{e.text}</span>
                </div>
              ))
            )}
          </div>
        </section>

        {scores && (
          <section>
            <h2 className="text-sm font-medium mb-2">Last answer · rubric</h2>
            <div className="flex flex-wrap gap-2">
              {Object.entries(scores.dimensions).map(([name, value]) => (
                <span
                  key={name}
                  className="px-2 py-1 rounded bg-slate-100 text-xs text-slate-700"
                >
                  {name} {Math.round(value * 100)}
                </span>
              ))}
            </div>
            {scores.critique && (
              <p className="mt-2 text-xs text-slate-500">{scores.critique}</p>
            )}
          </section>
        )}
      </div>
    </main>
  );
}
