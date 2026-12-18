function fmt(v) {
  return v == null || Number.isNaN(Number(v)) ? "N/A" : Number(v).toFixed(2);
}

export default function TechnicalDetailPanels({
  snapshot,
  levels,
  structure,
  breadth,
  coverage,
  jobs,
}) {
  const v = snapshot?.values || {};
  const lv = levels?.levels || {};
  const st = structure?.structure || {};
  const br = breadth?.latest || {};

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
          Momentum &amp; Volatility
        </h3>
        <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
          <div>StochRSI K / D: {fmt(v.stoch_rsi_k)} / {fmt(v.stoch_rsi_d)}</div>
          <div>CCI (20): {fmt(v.cci_20)}</div>
          <div>Williams %R: {fmt(v.williams_r_14)}</div>
          <div>ROC (10): {fmt(v.roc_10)}%</div>
          <div>BB Bandwidth: {fmt(v.bb_bandwidth)}%</div>
          <div>HV (20): {fmt(v.hv_20)}%</div>
        </div>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
          Price Levels &amp; Market Structure
        </h3>
        <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
          <div>PDH / PDL: {fmt(lv.pdh)} / {fmt(lv.pdl)}</div>
          <div>CPR Top / Bot: {fmt(lv.cpr_top)} / {fmt(lv.cpr_bottom)}</div>
          <div>ORH15 / ORL15: {fmt(lv.orh_15)} / {fmt(lv.orl_15)}</div>
          <div>Bias: {st.market_bias || "N/A"}</div>
          <div>Support: {fmt(st.nearest_support)}</div>
          <div>Resistance: {fmt(st.nearest_resistance)}</div>
        </div>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
          Available-Stock-Universe Breadth
        </h3>
        {breadth?.available ? (
          <div className="mt-3 grid grid-cols-2 gap-3 text-sm">
            <div>Adv / Dec: {br.advance_count ?? "N/A"} / {br.decline_count ?? "N/A"}</div>
            <div>A/D Ratio: {fmt(br.advance_decline_ratio)}</div>
            <div>Above EMA 20: {fmt(br.pct_above_ema_20)}%</div>
            <div>Above SMA 50: {fmt(br.pct_above_sma_50)}%</div>
          </div>
        ) : (
          <p className="mt-3 text-sm text-slate-400">Breadth data unavailable.</p>
        )}
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
          Feature Store Coverage &amp; Jobs
        </h3>
        <p className="mt-2 text-sm text-slate-300">
          Computed feature rows: <span className="font-semibold">{coverage?.total_feature_rows ?? 0}</span>
        </p>
        <p className="mt-1 text-xs text-slate-400">
          Recent computation jobs: {jobs?.length ?? 0}
        </p>
      </div>
    </div>
  );
}
