export default function CandlestickChart({
  series = [],
  showEma = true,
  showBands = false,
  patterns = [],
  selectedPatternId = null,
}) {
  if (!series.length) {
    const tsIndex = new Map(
    series.map((b, i) => [new Date(b.timestamp).getTime(), i])
  );
  const selectedPat = patterns.find((p) => p.id === selectedPatternId) || null;

  return (
      <div className="flex h-64 items-center justify-center rounded-xl border border-slate-800 bg-slate-900 text-sm text-slate-400">
        No candle series available for the selected instrument/timeframe.
      </div>
    );
  }

  const width = 760;
  const height = 260;
  const padX = 16;
  const padY = 16;

  const lows = series.map((d) => d.low);
  const highs = series.map((d) => d.high);
  const minP = Math.min(...lows);
  const maxP = Math.max(...highs);
  const span = Math.max(maxP - minP, 1e-6);

  const yScale = (price) =>
    height - padY - ((price - minP) / span) * (height - padY * 2);
  const stepX = (width - padX * 2) / Math.max(series.length, 1);

  const buildLine = (key) => {
    const pts = series
      .map((d, i) => {
        const val = d.features?.[key];
        if (val == null || Number.isNaN(Number(val))) return null;
        return `${(padX + i * stepX + stepX / 2).toFixed(1)},${yScale(Number(val)).toFixed(1)}`;
      })
      .filter(Boolean);
    return pts.join(" ");
  };

  const tsIndex = new Map(
    series.map((b, i) => [new Date(b.timestamp).getTime(), i])
  );
  const selectedPat = patterns.find((p) => p.id === selectedPatternId) || null;

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
      <div className="mb-2 flex items-center justify-between text-xs text-slate-400">
        <span>Historical OHLC Chart ({series.length} bars)</span>
        <span>
          Range: {minP.toFixed(2)} – {maxP.toFixed(2)}
        </span>
      </div>
      <svg viewBox={`0 0 ${width} ${height}`} className="h-64 w-full">
        {series.map((bar, idx) => {
          const x = padX + idx * stepX + stepX / 2;
          const yHigh = yScale(bar.high);
          const yLow = yScale(bar.low);
          const yOpen = yScale(bar.open);
          const yClose = yScale(bar.close);
          const isUp = bar.close >= bar.open;
          const color = isUp ? "#34d399" : "#fb7185";
          const bodyTop = Math.min(yOpen, yClose);
          const bodyH = Math.max(Math.abs(yClose - yOpen), 1.5);
          const barW = Math.max(Math.min(stepX * 0.6, 8), 2);
          const tsIndex = new Map(
    series.map((b, i) => [new Date(b.timestamp).getTime(), i])
  );
  const selectedPat = patterns.find((p) => p.id === selectedPatternId) || null;

  return (
            <g key={bar.timestamp}>
              <line x1={x} y1={yHigh} x2={x} y2={yLow} stroke={color} strokeWidth="1" />
              <rect
                x={x - barW / 2}
                y={bodyTop}
                width={barW}
                height={bodyH}
                fill={color}
              />
            </g>
          );
        })}

        {showEma && (
          <>
            <polyline fill="none" stroke="#38bdf8" strokeWidth="1.5" points={buildLine("ema_5")} />
            <polyline fill="none" stroke="#f59e0b" strokeWidth="1.5" points={buildLine("ema_21")} />
          </>
        )}
        {showBands && (
          <>
            <polyline fill="none" stroke="#a78bfa" strokeDasharray="3 3" strokeWidth="1" points={buildLine("bb_upper")} />
            <polyline fill="none" stroke="#a78bfa" strokeDasharray="3 3" strokeWidth="1" points={buildLine("bb_lower")} />
          </>
        )}

        {selectedPat && selectedPat.confirmation_level != null && selectedPat.invalidation_level != null && (
          <>
            <line
              x1={padX}
              y1={yScale(Number(selectedPat.confirmation_level))}
              x2={width - padX}
              y2={yScale(Number(selectedPat.confirmation_level))}
              stroke="#34d399"
              strokeDasharray="4 4"
              strokeWidth="1"
            />
            <line
              x1={padX}
              y1={yScale(Number(selectedPat.invalidation_level))}
              x2={width - padX}
              y2={yScale(Number(selectedPat.invalidation_level))}
              stroke="#fb7185"
              strokeDasharray="4 4"
              strokeWidth="1"
            />
          </>
        )}

        {patterns.map((pat) => {
          const idx = tsIndex.get(new Date(pat.pattern_end_timestamp).getTime());
          if (idx === undefined) return null;
          const bar = series[idx];
          const x = padX + idx * stepX + stepX / 2;
          const isSel = pat.id === selectedPatternId;
          const isBull = pat.direction === "BULLISH";
          const isBear = pat.direction === "BEARISH";
          const color = isBull ? "#34d399" : isBear ? "#fb7185" : "#38bdf8";
          const y = isBull ? Math.min(height - 6, yScale(bar.low) + 10) : Math.max(8, yScale(bar.high) - 10);
          const pts = isBull
            ? `${x},${y - 5} ${x - 4},${y + 3} ${x + 4},${y + 3}`
            : isBear
            ? `${x},${y + 5} ${x - 4},${y - 3} ${x + 4},${y - 3}`
            : `${x},${y - 4} ${x + 4},${y} ${x},${y + 4} ${x - 4},${y}`;
          return (
            <g key={`pat-${pat.id}`} data-testid={`pattern-marker-${pat.id}`}>
              <polygon points={pts} fill={color} stroke={isSel ? "#ffffff" : "none"} strokeWidth={isSel ? "1.5" : "0"} />
              {isSel && (
                <text x={x} y={isBull ? y + 13 : y - 7} textAnchor="middle" fill="#e2e8f0" fontSize="9">
                  {pat.pattern_name}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
