import type { Report } from "../lib/api";
import { bandClass } from "../lib/bands";
import RoundSection from "./RoundSection";

function List({ title, items }: { title: string; items: string[] }) {
  return (
    <section>
      <h3 className="text-sm font-medium mb-1">{title}</h3>
      {items.length === 0 ? (
        <div className="text-sm text-slate-400">—</div>
      ) : (
        <ul className="list-disc list-inside text-sm text-slate-700 space-y-0.5">
          {items.map((item, i) => (
            <li key={i}>{item}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The cross-round report (Phase 4): overall band/score, a cross-round summary and
 *  strengths/gaps/remediation, then a collapsible per-round breakdown. */
export default function ReportView({ report }: { report: Report }) {
  const band = report.overall_band;
  const pct =
    report.overall_score === null
      ? null
      : Math.round(report.overall_score * 100);

  return (
    <div className="space-y-6">
      <section className="flex items-center gap-4">
        <div>
          <div className="text-4xl font-semibold tabular-nums">
            {pct === null ? "—" : pct}
          </div>
          <div className="text-xs text-slate-500">overall score</div>
        </div>
        <span
          className={`px-2 py-1 rounded text-sm font-medium ${bandClass(band)}`}
          data-testid="report-band"
        >
          {band}
        </span>
      </section>

      {report.summary && (
        <p className="text-sm text-slate-700">{report.summary}</p>
      )}

      <section>
        <h3 className="text-sm font-medium mb-2">Rounds</h3>
        {report.rounds.length === 0 ? (
          <div className="text-sm text-slate-500">No rounds recorded.</div>
        ) : (
          <div className="space-y-2">
            {report.rounds.map((round, i) => (
              <RoundSection
                key={round.round_type}
                round={round}
                defaultOpen={i === 0}
              />
            ))}
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <List title="Strengths" items={report.strengths} />
        <List title="Gaps" items={report.gaps} />
        <List title="Remediation" items={report.remediation} />
      </div>
    </div>
  );
}
