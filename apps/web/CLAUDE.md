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

## Phase 2 scope here (Voice layer — minimal client)
Phase 0 (sign-in, dashboard, upload) and Phase 1 (screening surfacing) are **done**. The
backend is the heavy part of Phase 2; the web job is a **minimal "voice test" screen** to
prove the spoken round-trip — not the full interview UI (that is Phase 3):
- Capture mic via Web Audio API / MediaRecorder; stream `audio_chunk` over a native
  WebSocket to the session endpoint.
- Play incoming `tts_chunk`; show clear listening / speaking / thinking state.
- Client-side barge-in: when the user starts speaking, immediately stop interviewer audio.
- Surface the per-turn latency breakdown returned in `state_update`.
- Keep one typed WS message module mirroring the backend contract (docs/01 §10).
- All URLs from `import.meta.env`; server is source of truth; no browser storage of app
  data; no Monaco / report UI yet (Phase 3+).
