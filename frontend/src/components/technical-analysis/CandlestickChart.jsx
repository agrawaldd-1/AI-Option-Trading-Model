export default function CandlestickChart({
  series = [],
  showEma = true,
  showBands = false,
  patterns = [],
  selectedPatternId = null,
  swings = [],
  structureEvents = [],
  zones = [],
  setups = [],
  selectedSetupId = null,
  overlays = {},
  priceLevels = null,
  chartPattern = null,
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

        {overlays.zones &&
          zones
            .filter((z) => !z.zone_type?.includes("FVG"))
            .map((z) => {
              const yTop = yScale(Number(z.zone_high));
              const yBot = yScale(Number(z.zone_low));
              const fill = z.direction === "BULLISH" ? "rgba(52, 211, 153, 0.14)" : "rgba(251, 113, 133, 0.14)";
              const stroke = z.direction === "BULLISH" ? "#34d399" : "#fb7185";
              return (
                <rect
                  key={`zone-${z.id}`}
                  x={padX}
                  y={Math.min(yTop, yBot)}
                  width={width - padX * 2}
                  height={Math.max(Math.abs(yBot - yTop), 2)}
                  fill={fill}
                  stroke={stroke}
                  strokeOpacity="0.4"
                  strokeWidth="0.8"
                />
              );
            })}

        {overlays.fvg &&
          zones
            .filter((z) => z.zone_type?.includes("FVG"))
            .map((z) => {
              const yTop = yScale(Number(z.zone_high));
              const yBot = yScale(Number(z.zone_low));
              return (
                <rect
                  key={`fvg-${z.id}`}
                  x={padX}
                  y={Math.min(yTop, yBot)}
                  width={width - padX * 2}
                  height={Math.max(Math.abs(yBot - yTop), 2)}
                  fill="rgba(56, 189, 248, 0.12)"
                  stroke="#38bdf8"
                  strokeDasharray="2 2"
                  strokeWidth="0.8"
                />
              );
            })}

        {overlays.levels && priceLevels?.pdh != null && (
          <line x1={padX} y1={yScale(Number(priceLevels.pdh))} x2={width - padX} y2={yScale(Number(priceLevels.pdh))} stroke="#eab308" strokeDasharray="5 3" strokeWidth="1" />
        )}
        {overlays.levels && priceLevels?.pdl != null && (
          <line x1={padX} y1={yScale(Number(priceLevels.pdl))} x2={width - padX} y2={yScale(Number(priceLevels.pdl))} stroke="#eab308" strokeDasharray="5 3" strokeWidth="1" />
        )}

        {overlays.swings &&
          swings.map((sw) => {
            const idx = tsIndex.get(new Date(sw.pivot_timestamp).getTime());
            if (idx === undefined) return null;
            const x = padX + idx * stepX + stepX / 2;
            const isHigh = sw.swing_type === "SWING_HIGH";
            const y = isHigh ? Math.max(10, yScale(Number(sw.price)) - 6) : Math.min(height - 6, yScale(Number(sw.price)) + 10);
            return (
              <text key={`sw-${sw.id}`} x={x} y={y} textAnchor="middle" fill={isHigh ? "#fbbf24" : "#60a5fa"} fontSize="8">
                {sw.structure_label || (isHigh ? "SH" : "SL")}
              </text>
            );
          })}

        {overlays.events &&
          structureEvents
            .filter((e) => ["BOS", "CHOCH", "LIQUIDITY_SWEEP"].includes(e.event_type))
            .map((ev) => {
              const idx = tsIndex.get(new Date(ev.detected_at).getTime() - 300000) ?? tsIndex.get(new Date(ev.origin_timestamp).getTime());
              if (idx === undefined) return null;
              const x = padX + idx * stepX + stepX / 2;
              return (
                <text key={`ev-${ev.id}`} x={x} y={14} textAnchor="middle" fill="#c084fc" fontSize="8">
                  {ev.event_type}
                </text>
              );
            })}

        {overlays.setups &&
          setups.map((st) => {
            const idx = tsIndex.get(new Date(st.detected_at).getTime() - 300000);
            if (idx === undefined) return null;
            const x = padX + idx * stepX + stepX / 2;
            const isSel = st.id === selectedSetupId;
            const color = st.direction === "BULLISH" ? "#34d399" : st.direction === "BEARISH" ? "#fb7185" : "#94a3b8";
            return (
              <circle
                key={`st-${st.id}`}
                cx={x}
                cy={height - 10}
                r={isSel ? 5 : 3.5}
                fill={color}
                stroke={isSel ? "#ffffff" : "none"}
                strokeWidth={isSel ? 1.5 : 0}
              />
            );
          })}

        {chartPattern?.boundaries?.map((b, idx) => {
          if (!b.start_timestamp || !b.end_timestamp) return null;
          const i1 = tsIndex.get(new Date(b.start_timestamp).getTime());
          const i2 = tsIndex.get(new Date(b.end_timestamp).getTime());
          if (i1 === undefined || i2 === undefined) return null;
          const x1 = padX + i1 * stepX + stepX / 2;
          const x2 = padX + i2 * stepX + stepX / 2;
          const stroke = b.boundary_name?.includes("NECKLINE")
            ? "#fbbf24"
            : b.boundary_name?.includes("LOWER") || b.boundary_name?.includes("SUPPORT")
            ? "#34d399"
            : "#38bdf8";
          return (
            <line
              key={`cp-bnd-${idx}`}
              data-testid={`cp-boundary-${b.boundary_name}`}
              x1={x1}
              y1={yScale(Number(b.start_price))}
              x2={x2}
              y2={yScale(Number(b.end_price))}
              stroke={stroke}
              strokeWidth="1.6"
            />
          );
        })}
        {chartPattern?.reference_boundary != null && (
          <line
            x1={padX}
            y1={yScale(Number(chartPattern.reference_boundary))}
            x2={width - padX}
            y2={yScale(Number(chartPattern.reference_boundary))}
            stroke="#38bdf8"
            strokeDasharray="4 4"
            strokeWidth="1.2"
          />
        )}
        {chartPattern?.invalidation_level != null && (
          <line
            x1={padX}
            y1={yScale(Number(chartPattern.invalidation_level))}
            x2={width - padX}
            y2={yScale(Number(chartPattern.invalidation_level))}
            stroke="#fb7185"
            strokeDasharray="4 4"
            strokeWidth="1.2"
          />
        )}
        {chartPattern?.anchors?.map((a, idx) => {
          const i = tsIndex.get(new Date(a.pivot_timestamp).getTime());
          if (i === undefined) return null;
          const x = padX + i * stepX + stepX / 2;
          const y = yScale(Number(a.price));
          return <circle key={`cp-anc-${idx}`} cx={x} cy={y} r="4" fill="#fbbf24" stroke="#0f172a" strokeWidth="1" />;
        })}
        {chartPattern?.breakout_timestamp && (() => {
          const bTs = new Date(chartPattern.breakout_timestamp).getTime();
          const bIdx = series.findIndex((s) => new Date(s.timestamp).getTime() <= bTs && new Date(s.candle_close_time || s.timestamp).getTime() >= bTs);
          if (bIdx < 0) return null;
          const bx = padX + bIdx * stepX + stepX / 2;
          const by = yScale(Number(series[bIdx].close));
          return (
            <circle
              data-testid="cp-breakout-marker"
              cx={bx}
              cy={by}
              r="5"
              fill={chartPattern.breakout_direction === "BULLISH" ? "#34d399" : "#fb7185"}
              stroke="#ffffff"
              strokeWidth="1.2"
            />
          );
        })()}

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
