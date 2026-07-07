import type { RoundReport } from "../lib/api";
import { bandClass } from "../lib/bands";

/** One round's collapsible breakdown: score + band header, rubric dimensions with evidence,
 *  and that round's transcript. Rendered per round by the cross-round `ReportView`. */
export default function RoundSection({
  round,
  defaultOpen = false,
}: {
  round: RoundReport;
  defaultOpen?: boolean;
}) {
  const pct = round.score === null ? null : Math.round(round.score * 100);

  return (
    <details
      open={defaultOpen}
      className="rounded border bg-white"
      data-testid="round-section"
    >
      <summary className="flex cursor-pointer items-center justify-between gap-3 px-4 py-3">
        <span className="font-medium">
          {round.round_label || round.round_type}
        </span>
        <span className="flex items-center gap-2">
          <span className="text-sm tabular-nums text-slate-500">
            {pct === null ? "—" : `${pct}%`}
          </span>
          <span
            className={`rounded px-2 py-0.5 text-xs font-medium ${bandClass(round.band)}`}
            data-testid="round-band"
          >
            {round.band}
          </span>
        </span>
      </summary>

      <div className="space-y-4 border-t px-4 py-3">
        <section>
          <h4 className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-500">
            Rubric dimensions
          </h4>
          {round.per_competency.length === 0 ? (
            <div className="text-sm text-slate-500">No dimensions scored.</div>
          ) : (
            <ul className="space-y-2">
              {round.per_competency.map((c) => (
                <li key={c.name} className="border-b pb-2 last:border-b-0">
                  <div className="flex items-center justify-between text-sm">
                    <span className="font-medium">{c.name}</span>
                    <span className="tabular-nums text-slate-500">
                      {c.score === null ? "—" : `${Math.round(c.score * 100)}%`}
                    </span>
                  </div>
                  {c.evidence && (
                    <p className="mt-0.5 text-xs italic text-slate-500">
                      “{c.evidence}”
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>

        {round.transcript.length > 0 && (
          <section>
            <h4 className="mb-1 text-xs font-medium uppercase tracking-wide text-slate-500">
              Transcript
            </h4>
            <div className="space-y-1.5">
              {round.transcript.map((t) => (
                <div key={t.seq} className="text-sm">
                  <span
                    className={
                      t.speaker === "interviewer"
                        ? "font-medium text-slate-900"
                        : "font-medium text-blue-700"
                    }
                  >
                    {t.speaker === "interviewer" ? "Interviewer" : "You"}:
                  </span>{" "}
                  <span className="text-slate-700">{t.text}</span>
                </div>
              ))}
            </div>
          </section>
        )}
      </div>
    </details>
  );
}
