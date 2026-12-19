import { useEffect, useState } from "react";
import { RefreshCw, XCircle } from "lucide-react";
import CandlestickChart from "../components/technical-analysis/CandlestickChart";
import TimeframeSelector from "../components/technical-analysis/TimeframeSelector";
import {
  fetchChartPatternDetail,
  fetchChartPatternHistory,
  fetchChartPatternQuality,
  fetchChartPatternStatistics,
} from "../services/chartPatternsApi";
import { fetchTechnicalSeries } from "../services/technicalAnalysisApi";

const TF_MS = { "5m": 300000, "15m": 900000, "1h": 3600000, "1d": 86400000 };

export default function ChartPatterns() {
  const [timeframe, setTimeframe] = useState("15m");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [typeFilter, setTypeFilter] = useState("ALL");
  const [asOfTimestamp, setAsOfTimestamp] = useState("");

  const [patterns, setPatterns] = useState([]);
  const [selected, setSelected] = useState(null);
  const [detail, setDetail] = useState(null);
  const [stats, setStats] = useState(null);
  const [quality, setQuality] = useState(null);
  const [series, setSeries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadSelection = async (pat) => {
    setSelected(pat);
    if (!pat) {
      setDetail(null);
      return;
    }
    try {
      const asOfIso = asOfTimestamp ? new Date(asOfTimestamp).toISOString() : null;
      const [detRes, serRes] = await Promise.all([
        fetchChartPatternDetail(pat.id, asOfIso),
        fetchTechnicalSeries("NSE:NIFTY50-INDEX", timeframe, 120, {
          end_ts: asOfIso || new Date(new Date(pat.detected_at).getTime() + 15 * (TF_MS[timeframe] || 900000)).toISOString(),
        }),
      ]);
      setDetail(detRes);
      setSeries(serRes.items || []);
    } catch {
      setDetail(pat);
    }
  };

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    try {
      const asOfIso = asOfTimestamp ? new Date(asOfTimestamp).toISOString() : null;
      const params = { symbol: "NSE:NIFTY50-INDEX", timeframe, pattern_version: "1.0.1", limit: 50 };
      if (statusFilter !== "ALL") params.status = statusFilter;
      if (typeFilter !== "ALL") params.pattern_type = typeFilter;
      if (asOfIso) params.as_of_timestamp = asOfIso;

      const [histRes, statRes, qualRes, serRes] = await Promise.all([
        fetchChartPatternHistory(params),
        fetchChartPatternStatistics("NSE:NIFTY50-INDEX", timeframe, asOfIso),
        fetchChartPatternQuality(),
        fetchTechnicalSeries("NSE:NIFTY50-INDEX", timeframe, 120),
      ]);
      const items = histRes.items || [];
      setPatterns(items);
      setStats(statRes);
      setQuality(qualRes);
      setSeries(serRes.items || []);
      if (items[0]) {
        await loadSelection(items[0]);
      } else {
        setSelected(null);
        setDetail(null);
      }
    } catch (err) {
      setError(err?.message || "Failed to load chart pattern data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [timeframe, statusFilter, typeFilter, asOfTimestamp]);

  const latestQual = quality?.items?.[0];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h2 className="text-2xl font-bold tracking-tight">Chart Pattern Analysis</h2>
            <span className="rounded-full border border-sky-500/40 bg-sky-500/10 px-2.5 py-0.5 text-xs font-medium text-sky-300">
              NIFTY 50 · Historical / Offline Mode
            </span>
          </div>
          <p className="text-sm text-slate-400">
            18 deterministic chart formations with causal swing anchors, boundaries, and lifecycle confirmation.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <TimeframeSelector value={timeframe} onChange={setTimeframe} />
          <select
            aria-label="Chart Pattern Status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
          >
            <option value="ALL">All Statuses</option>
            <option value="CONFIRMED">Confirmed</option>
            <option value="PENDING_CONFIRMATION">Pending</option>
            <option value="INVALIDATED">Invalidated</option>
            <option value="EXPIRED">Expired</option>
          </select>
          <select
            aria-label="Chart Pattern Type"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
          >
            <option value="ALL">All 18 Patterns</option>
            <option value="DOUBLE_TOP">Double Top</option>
            <option value="DOUBLE_BOTTOM">Double Bottom</option>
            <option value="HEAD_AND_SHOULDERS">Head &amp; Shoulders</option>
            <option value="INVERSE_HEAD_AND_SHOULDERS">Inverse H&amp;S</option>
            <option value="RISING_WEDGE">Rising Wedge</option>
            <option value="FALLING_WEDGE">Falling Wedge</option>
            <option value="ROUNDING_TOP">Rounding Top</option>
            <option value="ROUNDING_BOTTOM">Rounding Bottom</option>
            <option value="BULL_FLAG">Bull Flag</option>
            <option value="BEAR_FLAG">Bear Flag</option>
            <option value="ASCENDING_TRIANGLE">Ascending Triangle</option>
            <option value="DESCENDING_TRIANGLE">Descending Triangle</option>
            <option value="SYMMETRICAL_TRIANGLE">Symmetrical Triangle</option>
            <option value="RECTANGLE">Rectangle</option>
            <option value="CUP_AND_HANDLE">Cup &amp; Handle</option>
            <option value="BROADENING_FORMATION">Broadening Formation</option>
            <option value="DIAMOND_TOP">Diamond Top</option>
            <option value="DIAMOND_BOTTOM">Diamond Bottom</option>
          </select>
          <input
            type="datetime-local"
            aria-label="As-Of Timestamp"
            value={asOfTimestamp}
            onChange={(e) => setAsOfTimestamp(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
          />
          {asOfTimestamp && (
            <button
              type="button"
              onClick={() => setAsOfTimestamp("")}
              className="rounded-lg border border-slate-700 bg-slate-800 px-2.5 py-1.5 text-xs text-slate-300 hover:bg-slate-700"
            >
              Clear As-Of
            </button>
          )}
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

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Total Detected</div>
          <div className="mt-1 text-lg font-bold">{stats?.total_detected ?? patterns.length}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Confirmed</div>
          <div className="mt-1 text-lg font-bold text-emerald-400">{stats?.by_status?.CONFIRMED ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Invalidated / Expired</div>
          <div className="mt-1 text-lg font-bold text-amber-300">
            {(stats?.by_status?.INVALIDATED ?? 0) + (stats?.by_status?.EXPIRED ?? 0)}
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Quality Audit</div>
          <div className="mt-1 text-lg font-bold text-sky-300">{latestQual?.quality_audit_status || "PENDING"}</div>
        </div>
      </div>

      <CandlestickChart series={series} showEma={true} showBands={false} chartPattern={detail} />

      {detail && (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-slate-100">
              {detail.pattern_type} ({detail.direction_hypothesis}) — {detail.status}
            </span>
            <span className="text-xs text-slate-400">
              v{detail.pattern_version} · Structure v{detail.structure_version} · Volume: {detail.volume_confirmation_status}
            </span>
          </div>
          <div className="mt-2 grid gap-2 text-xs text-slate-300 md:grid-cols-3">
            <div>Formation: {detail.formation_start} → {detail.formation_end}</div>
            <div>Boundary: {detail.reference_boundary ?? "N/A"} | Invalidation: {detail.invalidation_level ?? "N/A"}</div>
            <div>
              Retest: {detail.retest_status} | Breakout: {detail.breakout_direction || "N/A"}
              {detail.confirmed_at ? ` @ ${detail.confirmed_at}` : ""}
            </div>
          </div>
          {detail.evidence?.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-xs text-slate-300">
              {detail.evidence.map((ev, idx) => (
                <li key={idx}>{ev}</li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
          Historical Chart Formations ({patterns.length})
        </h3>
        {patterns.length === 0 ? (
          <p className="mt-3 text-sm text-slate-400">No chart patterns found for the selected filters.</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Pattern</th>
                  <th className="py-2 pr-4">Category</th>
                  <th className="py-2 pr-4">Hypothesis</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2">Detected At</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {patterns.map((p) => (
                  <tr
                    key={p.id}
                    onClick={() => loadSelection(p)}
                    className={`cursor-pointer hover:bg-slate-800/40 ${selected?.id === p.id ? "bg-slate-800/60" : ""}`}
                  >
                    <td className="py-2 pr-4 font-medium">{p.pattern_type}</td>
                    <td className="py-2 pr-4">{p.category}</td>
                    <td className="py-2 pr-4">{p.direction_hypothesis}</td>
                    <td className="py-2 pr-4">{p.status}</td>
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
