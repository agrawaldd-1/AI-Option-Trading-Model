export default function PatternDetails({ pattern }) {
  if (!pattern) {
    return (
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-5 text-sm text-slate-400">
        Select a detected pattern from the history table to inspect geometry, lifecycle levels, and context.
      </div>
    );
  }

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-5 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold text-slate-100">
          {pattern.pattern_name} ({pattern.timeframe} · {pattern.direction})
        </h3>
        <span className="rounded-full border border-slate-700 bg-slate-800 px-2.5 py-0.5 text-xs">
          {pattern.confirmation_status}
        </span>
      </div>

      <div className="grid gap-2 text-xs text-slate-300 sm:grid-cols-2">
        <div>Detected: {pattern.detected_at}</div>
        <div>Context: {pattern.context_status}</div>
        <div>Confirmation Level: {pattern.confirmation_level}</div>
        <div>Invalidation Level: {pattern.invalidation_level}</div>
        <div>Pattern Version: {pattern.pattern_version}</div>
        <div>Feature Version: {pattern.feature_version}</div>
        <div>Confirmed At: {pattern.confirmed_at || "—"}</div>
        <div>Invalidated At: {pattern.invalidated_at || "—"}</div>
      </div>

      <div>
        <span className="text-xs font-semibold uppercase text-slate-400">Evidence</span>
        <ul className="mt-1 list-disc pl-5 text-xs text-slate-300">
          {(pattern.evidence || []).map((ev, idx) => (
            <li key={idx}>{ev}</li>
          ))}
        </ul>
      </div>
    </div>
  );
}
