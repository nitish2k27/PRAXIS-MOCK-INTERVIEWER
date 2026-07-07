// Band → Tailwind style map for report/round band chips. Shared so the overall band (ReportView)
// and per-round bands (RoundSection) render consistently.

export const BAND_STYLES: Record<string, string> = {
  strong: "bg-green-100 text-green-800",
  "lean hire": "bg-emerald-100 text-emerald-800",
  borderline: "bg-amber-100 text-amber-800",
  "not yet": "bg-red-100 text-red-800",
  incomplete: "bg-slate-100 text-slate-600",
};

export function bandClass(band: string): string {
  return BAND_STYLES[band] ?? "bg-slate-100 text-slate-600";
}
