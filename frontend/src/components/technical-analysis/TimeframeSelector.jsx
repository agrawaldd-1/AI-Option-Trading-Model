const TIMEFRAMES = [
  { value: "5m", label: "5M" },
  { value: "15m", label: "15M" },
  { value: "1h", label: "1H" },
  { value: "1d", label: "1D" },
];

export default function TimeframeSelector({ value, onChange }) {
  return (
    <div className="inline-flex rounded-lg border border-slate-700 bg-slate-900 p-1">
      {TIMEFRAMES.map((tf) => (
        <button
          key={tf.value}
          type="button"
          onClick={() => onChange(tf.value)}
          className={`rounded-md px-3 py-1 text-xs font-semibold transition ${
            value === tf.value
              ? "bg-emerald-500/20 text-emerald-300"
              : "text-slate-400 hover:text-slate-200"
          }`}
        >
          {tf.label}
        </button>
      ))}
    </div>
  );
}
