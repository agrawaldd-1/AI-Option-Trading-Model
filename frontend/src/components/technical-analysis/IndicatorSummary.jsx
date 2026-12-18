function fmt(val, digits = 2) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "N/A";
  return Number(val).toFixed(digits);
}

export default function IndicatorSummary({ snapshot }) {
  const vals = snapshot?.values || {};
  const unavailable = snapshot?.unavailable_features || [];
  const volumeUnavailable = unavailable.includes("volume_suite");

  const cards = [
    { label: "RSI (14)", value: fmt(vals.rsi_14) },
    { label: "ADX (14)", value: fmt(vals.adx_14) },
    { label: "ATR (14)", value: fmt(vals.atr_14) },
    { label: "MACD", value: fmt(vals.macd) },
    { label: "EMA Ribbon", value: vals.ema_ribbon_alignment || "N/A" },
    {
      label: "VWAP",
      value: volumeUnavailable ? "N/A (Unavailable)" : fmt(vals.vwap),
    },
  ];

  return (
    <div className="grid gap-3 sm:grid-cols-3 lg:grid-cols-6">
      {cards.map((c) => (
        <div
          key={c.label}
          className="rounded-xl border border-slate-800 bg-slate-900 p-4"
        >
          <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
            {c.label}
          </span>
          <p className="mt-2 text-lg font-semibold text-slate-100">{c.value}</p>
        </div>
      ))}
    </div>
  );
}
