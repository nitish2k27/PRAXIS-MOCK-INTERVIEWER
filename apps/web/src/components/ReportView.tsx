import type { Report } from "../lib/api";

const BAND_STYLES: Record<string, string> = {
  strong: "bg-green-100 text-green-800",
  "lean hire": "bg-emerald-100 text-emerald-800",
  borderline: "bg-amber-100 text-amber-800",
  "not yet": "bg-red-100 text-red-800",
  incomplete: "bg-slate-100 text-slate-600",
};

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

export default function ReportView({ report }: { report: Report }) {
  const band = report.overall_band;
  const pct =
    report.round_score === null ? null : Math.round(report.round_score * 100);

  return (
    <div className="space-y-6">
      <section className="flex items-center gap-4">
        <div>
          <div className="text-4xl font-semibold tabular-nums">
            {pct === null ? "—" : pct}
          </div>
          <div className="text-xs text-slate-500">round score</div>
        </div>
        <span
          className={`px-2 py-1 rounded text-sm font-medium ${
            BAND_STYLES[band] ?? "bg-slate-100 text-slate-600"
          }`}
          data-testid="report-band"
        >
          {band}
        </span>
      </section>

      <section>
        <h3 className="text-sm font-medium mb-2">Per-competency</h3>
        {report.per_competency.length === 0 ? (
          <div className="text-sm text-slate-500">No competencies scored.</div>
        ) : (
          <ul className="space-y-2">
            {report.per_competency.map((c) => (
              <li key={c.name} className="border-b pb-2">
                <div className="flex items-center justify-between text-sm">
                  <span className="font-medium">{c.name}</span>
                  <span className="text-slate-500 tabular-nums">
                    {c.score === null ? "—" : `${Math.round(c.score * 100)}%`}
                  </span>
                </div>
                {c.evidence && (
                  <p className="text-xs text-slate-500 italic mt-0.5">
                    “{c.evidence}”
                  </p>
                )}
              </li>
            ))}
          </ul>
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
