import { useEffect, useState } from "react";
import {
  fetchBacktestPerformance,
  fetchBacktestReadiness,
  fetchBacktestRuns,
  fetchBacktestStatus,
} from "../services/api";

export default function Backtesting() {
  const [status, setStatus] = useState(null);
  const [readiness, setReadiness] = useState(null);
  const [runs, setRuns] = useState([]);
  const [perf, setPerf] = useState(null);

  useEffect(() => {
    async function load() {
      const [s, r, rs] = await Promise.all([
        fetchBacktestStatus(),
        fetchBacktestReadiness(),
        fetchBacktestRuns(20),
      ]);
      setStatus(s);
      setReadiness(r);
      setRuns(rs.items || []);
      if (rs.items?.length > 0) {
        const p = await fetchBacktestPerformance(rs.items[0].run_uid);
        setPerf(p.metrics || null);
      }
    }
    load();
  }, []);

  const fmt = (val, suffix = "") => (val === null || val === undefined ? "—" : `${val}${suffix}`);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Backtesting &amp; Performance Analytics</h2>
          <p className="text-sm text-slate-400">
            Phase 13 Isolated Simulation — Point-in-Time Replay, Virtual Execution &amp; Portfolio Analytics
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <span className="rounded bg-amber-950/70 px-2.5 py-1 font-medium text-amber-300 border border-amber-700/50">
            {status?.historical_backtest_status || "INSUFFICIENT_EXECUTION_DATA"}
          </span>
          <span className="rounded bg-slate-800 px-2.5 py-1 font-medium text-slate-300">
            Config v{status?.config_version || "1.0.0"}
          </span>
        </div>
      </div>

      <div className="rounded-lg border border-amber-700/40 bg-amber-950/20 p-4 text-xs text-amber-200">
        <strong>Data Readiness Notice:</strong> Valid historical intraday executable option quotes are{" "}
        <strong>UNAVAILABLE</strong> ({readiness?.intraday_executable_option_quotes_count ?? 0} intraday quotes;{" "}
        {readiness?.eod_options_contracts_count?.toLocaleString() ?? 0} EOD records). Equity curve and profitability
        metrics are omitted until genuine intraday options execution data is available (`options_profitability_claimed=false`).
      </div>

      <div className="grid gap-4 md:grid-cols-3 lg:grid-cols-6">
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Net Profit / Loss</div>
          <div className="mt-1 text-lg font-semibold text-white">INR {fmt(perf?.net_pnl_inr)}</div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Win Rate</div>
          <div className="mt-1 text-lg font-semibold text-white">
            {perf?.win_rate != null ? `${(perf.win_rate * 100).toFixed(2)}%` : "— %"}
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Profit Factor</div>
          <div className="mt-1 text-lg font-semibold text-white">{fmt(perf?.profit_factor)}</div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Max Drawdown</div>
          <div className="mt-1 text-lg font-semibold text-white">
            {perf?.max_drawdown_pct != null ? `${(perf.max_drawdown_pct * 100).toFixed(2)}%` : "— %"}
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Total Closed Trades</div>
          <div className="mt-1 text-lg font-semibold text-white">{perf?.closed_trades ?? "—"}</div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Expectancy / Trade</div>
          <div className="mt-1 text-lg font-semibold text-white">INR {fmt(perf?.expectancy_inr)}</div>
        </div>
      </div>

      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 space-y-2">
        <h3 className="text-base font-semibold text-white">Backtest Runs &amp; Data-Quality Audits</h3>
        {runs.length === 0 ? (
          <p className="text-xs text-slate-400">Equity curve unavailable — valid historical options execution data required.</p>
        ) : (
          <div className="max-h-56 overflow-auto text-xs">
            <table className="w-full text-left">
              <thead className="text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="py-1">Run UID</th>
                  <th className="py-1">Mode</th>
                  <th className="py-1">Status</th>
                  <th className="py-1">Duration</th>
                </tr>
              </thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.run_uid} className="border-b border-slate-800/60">
                    <td className="py-1 text-slate-300">{r.run_uid}</td>
                    <td className="py-1 text-slate-300">{r.mode}</td>
                    <td className="py-1 text-white font-medium">{r.status}</td>
                    <td className="py-1 text-slate-400">{r.duration_sec != null ? `${r.duration_sec}s` : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
