export default function PatternFilters({
  direction,
  onDirectionChange,
  status,
  onStatusChange,
}) {
  const dirs = ["ALL", "BULLISH", "BEARISH", "NEUTRAL"];
  const statuses = ["ALL", "CONFIRMED", "PENDING_CONFIRMATION", "INVALIDATED", "EXPIRED"];

  return (
    <div className="flex flex-wrap items-center gap-3">
      <div className="inline-flex rounded-lg border border-slate-700 bg-slate-900 p-1">
        {dirs.map((d) => (
          <button
            key={d}
            type="button"
            onClick={() => onDirectionChange(d)}
            className={`rounded-md px-2.5 py-1 text-xs font-semibold transition ${
              direction === d
                ? "bg-emerald-500/20 text-emerald-300"
                : "text-slate-400 hover:text-slate-200"
            }`}
          >
            {d}
          </button>
        ))}
      </div>

      <select
        aria-label="Confirmation Status"
        value={status}
        onChange={(e) => onStatusChange(e.target.value)}
        className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs text-slate-200"
      >
        {statuses.map((s) => (
          <option key={s} value={s}>
            {s}
          </option>
        ))}
      </select>
    </div>
  );
}
