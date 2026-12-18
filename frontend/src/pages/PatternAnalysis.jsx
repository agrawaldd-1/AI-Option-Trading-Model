import { useEffect, useState } from "react";
import { RefreshCw, XCircle } from "lucide-react";
import PatternDetails from "../components/patterns/PatternDetails";
import PatternFilters from "../components/patterns/PatternFilters";
import PatternStatistics from "../components/patterns/PatternStatistics";
import CandlestickChart from "../components/technical-analysis/CandlestickChart";
import TimeframeSelector from "../components/technical-analysis/TimeframeSelector";
import {
  fetchPatternHistory,
  fetchPatternQuality,
  fetchPatternStatistics,
} from "../services/patternsApi";
import { fetchTechnicalSeries } from "../services/technicalAnalysisApi";

export default function PatternAnalysis() {
  const [timeframe, setTimeframe] = useState("5m");
  const [direction, setDirection] = useState("ALL");
  const [statusFilter, setStatusFilter] = useState("ALL");

  const [patterns, setPatterns] = useState([]);
  const [selected, setSelected] = useState(null);
  const [stats, setStats] = useState(null);
  const [quality, setQuality] = useState(null);
  const [series, setSeries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const TF_MS = { "5m": 300000, "15m": 900000, "1h": 3600000, "1d": 86400000 };

  const alignChartToPattern = async (pat) => {
    if (!pat?.pattern_end_timestamp) return;
    try {
      const endMs = new Date(pat.pattern_end_timestamp).getTime() + 15 * (TF_MS[timeframe] || 300000);
      const serRes = await fetchTechnicalSeries("NSE:NIFTY50-INDEX", timeframe, 100, {
        end_ts: new Date(endMs).toISOString(),
      });
      setSeries(serRes.items || []);
    } catch {
      // Keep existing series if aligned fetch fails
    }
  };

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    try {
      const params = { symbol: "NSE:NIFTY50-INDEX", timeframe, limit: 50 };
      if (direction !== "ALL") params.direction = direction;
      if (statusFilter !== "ALL") params.confirmation_status = statusFilter;

      const [histRes, statRes, qualRes, serRes] = await Promise.all([
        fetchPatternHistory(params),
        fetchPatternStatistics("NSE:NIFTY50-INDEX", timeframe),
        fetchPatternQuality(),
        fetchTechnicalSeries("NSE:NIFTY50-INDEX", timeframe, 100),
      ]);
      const items = histRes.items || [];
      setPatterns(items);
      const firstPat = items[0] || null;
      setSelected(firstPat);
      setStats(statRes);
      setQuality(qualRes);
      if (firstPat?.pattern_end_timestamp) {
        const endMs = new Date(firstPat.pattern_end_timestamp).getTime() + 15 * (TF_MS[timeframe] || 300000);
        const alignedSer = await fetchTechnicalSeries("NSE:NIFTY50-INDEX", timeframe, 100, {
          end_ts: new Date(endMs).toISOString(),
        });
        setSeries(alignedSer.items || serRes.items || []);
      } else {
        setSeries(serRes.items || []);
      }
    } catch (err) {
      setError(err?.message || "Failed to load candlestick pattern data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [timeframe, direction, statusFilter]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h2 className="text-2xl font-bold tracking-tight">Pattern Analysis</h2>
            <span className="rounded-full border border-sky-500/40 bg-sky-500/10 px-2.5 py-0.5 text-xs font-medium text-sky-300">
              Historical / Offline Mode · NIFTY 50
            </span>
          </div>
          <p className="text-sm text-slate-400">
            Causal 23-pattern candlestick recognition, lifecycle confirmation, and Phase 4 v1.0.1 context.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <TimeframeSelector value={timeframe} onChange={setTimeframe} />
          <PatternFilters
            direction={direction}
            onDirectionChange={setDirection}
            status={statusFilter}
            onStatusChange={setStatusFilter}
          />
          <button
            type="button"
            onClick={loadAll}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div role="alert" className="flex items-center gap-3 rounded-lg border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-200">
          <XCircle className="h-5 w-5 shrink-0 text-rose-400" />
          <span>{error}</span>
        </div>
      )}

      <PatternStatistics stats={stats} quality={quality} />
      <CandlestickChart
        series={series}
        showEma={true}
        showBands={false}
        patterns={patterns}
        selectedPatternId={selected?.id ?? null}
      />
      <PatternDetails pattern={selected} />

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
          Historical Pattern Detections ({patterns.length})
        </h3>
        {patterns.length === 0 ? (
          <p className="mt-3 text-sm text-slate-400">
            No candlestick patterns found for the selected filters.
          </p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Pattern</th>
                  <th className="py-2 pr-4">Direction</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">Context</th>
                  <th className="py-2">Detected At</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {patterns.map((p) => (
                  <tr
                    key={p.id}
                    onClick={() => {
                      setSelected(p);
                      alignChartToPattern(p);
                    }}
                    className={`cursor-pointer hover:bg-slate-800/40 ${selected?.id === p.id ? "bg-slate-800/60" : ""}`}
                  >
                    <td className="py-2 pr-4 font-medium">{p.pattern_name}</td>
                    <td className="py-2 pr-4">{p.direction}</td>
                    <td className="py-2 pr-4">{p.confirmation_status}</td>
                    <td className="py-2 pr-4">{p.context_status}</td>
                    <td className="py-2 text-xs text-slate-400">{p.detected_at}</td>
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
