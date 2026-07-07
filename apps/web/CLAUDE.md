# Praxis Web — Agent Context (apps/web)

React + Vite + TypeScript SPA: auth, upload, the voice interview client, Monaco coding
panel, history/report views. Read the root `CLAUDE.md` first.

## Stack (locked — see docs/02)
- React 18 + Vite + TypeScript **strict**.
- Tailwind CSS.
- React Query (server state) + Zustand (local UI/session state). No Redux.
- Native WebSocket client; Web Audio API / MediaRecorder for mic + playback.
- `@monaco-editor/react` for the coding round.

## Rules specific to the frontend
- **No browser storage (localStorage/sessionStorage) for app data.** Server is source of
  truth; cache via React Query. Auth is httpOnly cookies (not readable by JS) — do not
  try to store tokens in JS.
- All API/WS URLs and config come from `import.meta.env` (Vite env), never hardcoded.
- The interview screen is voice-first: show clear listening / speaking / thinking state;
  barge-in must visibly cut off interviewer audio.
- WebSocket message types mirror the backend contract (see docs/01 §10). Keep a single
  typed message module shared across components.
- Components stay presentational where possible; data fetching via React Query hooks.

## Component inventory (see docs/05)
`AuthButton`, `DashboardHeader`, `SessionCard`, `UploadForm`, `ArchetypePicker`,
`SetupSummary`, `InterviewStage`, `InterviewControls`, `CodePanel`, `ReportView`,
`RoundSection`, `ConnectionBanner`.

## Commands
- Dev: `npm run dev`
- Quality gate: `tsc --noEmit && npm run lint && npm run test`

## Phase 2 — DONE (Voice layer — minimal client)
Phase 0, Phase 1, and Phase 2 are complete. Phase 2's web job was a **minimal "voice test"
screen** proving the spoken round-trip (not the full interview UI — that is Phase 3). What
exists, verified live:
- `screens/VoiceTest.tsx` (route `/voice-test`, linked from the dashboard) — Start/Stop,
  status (listening/thinking/speaking), interviewer text, per-turn latency table.
- `lib/voiceClient.ts` (`VoiceClient`) — mic capture via Web Audio (`AudioContext` +
  `ScriptProcessorNode`), downsample to 16 kHz, stream `audio_chunk` over a native
  WebSocket; play `tts_chunk`; **client-side barge-in** (RMS over local frame stops
  playback). URL from `VITE_WS_URL`.
- `lib/audio.ts` — pure PCM⇄base64 / downsample / RMS helpers (unit-tested).
- `lib/wsMessages.ts` — the single typed WS message module mirroring the backend (docs/01
  §10).
- Server is source of truth; no browser storage of app data; no Monaco / report UI yet.

## Phase 3 — DONE (real interview UI + report)
- `screens/Interview.tsx` (route `/sessions/:id/interview`) — connects to the session-scoped
  WS (`sessionWsUrl(sessionId)`), shows listening/thinking/speaking state, the running
  conversation transcript, per-answer rubric chips, and a round-complete banner linking to the
  report. On completion it invalidates the `report`/`session`/`sessions` queries.
- `components/ReportView.tsx` — overall band + round score, per-competency with evidence
  quotes, strengths/gaps/remediation. Rendered on `SessionDetail` when the session is
  `completed` (fetched via `useReport`). `SessionDetail` also shows a "Start interview" button
  while not yet completed.
- `lib/wsMessages.ts` — `StateUpdateMsg` extended with `intent`/`scores`/`round_complete`/
  `round_score` (+`RubricScores`). `lib/voiceClient.ts` — `sessionWsUrl(sessionId)` now
  requires the id; new `onTranscript`/`onScores`/`onRoundComplete` callbacks. `lib/api.ts` —
  `Report` type + `useReport` hook (`GET /sessions/{id}/report`).
- The Phase-2 `VoiceTest` screen + its dashboard link were removed; the WS endpoint now
  requires a screened `session_id`, so the standalone voice test no longer applies.

## Phase 4 — DONE (multi-round funnel UI)
The interview + report screens went multi-round, mirroring the Phase-4 backend controller.
- `lib/wsMessages.ts` — added `RoundTransitionMsg`; `StateUpdateMsg` gained `round_type`/
  `round_index`/`total_rounds`/`session_complete`. `lib/voiceClient.ts` — handles
  `round_transition`; new `onRound`/`onRoundTransition`/`onSessionComplete` callbacks (completion
  now keys off `session_complete`, not a single round).
- `screens/Interview.tsx` — top-bar "Round X of N · <Label>" chip, a round-transition banner, and a
  session-complete banner linking to the report; on completion it invalidates the report/session/
  sessions queries.
- `components/RoundSection.tsx` (new) — one round's collapsible breakdown (score, band, rubric
  dimensions with evidence, transcript). `components/ReportView.tsx` — overall band/score +
  cross-round summary + per-round `RoundSection`s. `lib/bands.ts` holds the shared band→style map.
- `lib/api.ts` — `Report` type is now cross-round (`rounds: RoundReport[]` + `overall_score`);
  `SessionDetail.tsx` heading → "Interview report".

## Phase 5 — NEXT
Not started. The coding round UI (Monaco `CodePanel` wired over WS, run-against-tests feedback)
follows the Phase 5 backend. Do not build ahead of it.
