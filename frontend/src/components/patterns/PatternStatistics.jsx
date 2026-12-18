export default function PatternStatistics({ stats, quality }) {
  const byStatus = stats?.by_status || {};
  const latestQual = quality?.items?.[0];

  return (
    <div className="grid gap-4 sm:grid-cols-5">
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <span className="text-xs uppercase text-slate-400">Total Detected</span>
        <p className="mt-1 text-xl font-bold">{stats?.total_detected ?? 0}</p>
      </div>
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <span className="text-xs uppercase text-slate-400">Confirmed</span>
        <p className="mt-1 text-xl font-bold text-emerald-300">{byStatus.CONFIRMED ?? 0}</p>
      </div>
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <span className="text-xs uppercase text-slate-400">Invalidated</span>
        <p className="mt-1 text-xl font-bold text-rose-300">{byStatus.INVALIDATED ?? 0}</p>
      </div>
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <span className="text-xs uppercase text-slate-400">Expired / Pending</span>
        <p className="mt-1 text-xl font-bold text-amber-300">
          {(byStatus.EXPIRED ?? 0) + (byStatus.PENDING_CONFIRMATION ?? 0)}
        </p>
      </div>
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <span className="text-xs uppercase text-slate-400">Quality Audit</span>
        <p className="mt-1 text-xl font-bold text-sky-300">
          {latestQual?.quality_audit_status || "N/A"}
        </p>
      </div>
    </div>
  );
}
