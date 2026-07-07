import { Link, useParams } from "react-router-dom";
import type { Me } from "../lib/api";
import { useReport, useSession } from "../lib/api";
import ScreeningResult from "../components/ScreeningResult";
import ReportView from "../components/ReportView";

export default function SessionDetail({ user: _user }: { user: Me }) {
  const { id = "" } = useParams();
  const session = useSession(id);
  const completed = session.data?.status === "completed";
  const report = useReport(id, completed);

  return (
    <main className="min-h-screen bg-slate-50">
      <header className="border-b bg-white">
        <div className="max-w-3xl mx-auto px-6 py-4 flex items-center justify-between">
          <div className="font-semibold">Praxis</div>
          <Link to="/" className="text-sm text-slate-600 hover:underline">
            ← Back to dashboard
          </Link>
        </div>
      </header>

      <div className="max-w-3xl mx-auto px-6 py-8 space-y-8">
        <section>
          <div className="flex items-center justify-between mb-6">
            <h1 className="text-2xl font-semibold">Screening result</h1>
            {session.data && !completed && (
              <Link
                to={`/sessions/${id}/interview`}
                className="px-4 py-2 rounded bg-slate-900 text-white text-sm hover:bg-slate-800"
              >
                Start interview
              </Link>
            )}
          </div>
          {session.isLoading && <div className="text-slate-500">Loading…</div>}
          {session.isError && (
            <div className="text-red-600 text-sm">
              Could not load this session.
            </div>
          )}
          {session.data && (
            <div className="rounded border bg-white p-6">
              <ScreeningResult session={session.data} />
            </div>
          )}
        </section>

        {completed && (
          <section>
            <h2 className="text-2xl font-semibold mb-6">Interview report</h2>
            {report.isLoading && (
              <div className="text-slate-500">Loading report…</div>
            )}
            {report.isError && (
              <div className="text-red-600 text-sm">
                Could not load the report.
              </div>
            )}
            {report.data && (
              <div className="rounded border bg-white p-6">
                <ReportView report={report.data} />
              </div>
            )}
          </section>
        )}
      </div>
    </main>
  );
}
