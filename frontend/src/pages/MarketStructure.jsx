import { useEffect, useState } from "react";
import { RefreshCw, XCircle } from "lucide-react";
import CandlestickChart from "../components/technical-analysis/CandlestickChart";
import TimeframeSelector from "../components/technical-analysis/TimeframeSelector";
import { fetchSetupHistory, fetchSetupQuality, fetchSetupStatistics } from "../services/setupsApi";
import {
  fetchMarketZones,
  fetchStructureEvents,
  fetchStructureOverview,
  fetchSwings,
} from "../services/structureApi";
import { fetchTechnicalSeries } from "../services/technicalAnalysisApi";

const TF_MS = { "5m": 300000, "15m": 900000, "1h": 3600000, "1d": 86400000 };

export default function MarketStructure() {
  const [timeframe, setTimeframe] = useState("15m");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [overlays, setOverlays] = useState({
    swings: true,
    events: true,
    zones: true,
    fvg: true,
    levels: true,
    setups: true,
  });

  const [overview, setOverview] = useState(null);
  const [swings, setSwings] = useState([]);
  const [events, setEvents] = useState([]);
  const [zones, setZones] = useState([]);
  const [setups, setSetups] = useState([]);
  const [selectedSetup, setSelectedSetup] = useState(null);
  const [stats, setStats] = useState(null);
  const [quality, setQuality] = useState(null);
  const [series, setSeries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const toggleOverlay = (key) => {
    setOverlays((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const alignChartToSetup = async (setup) => {
    if (!setup?.detected_at) return;
    try {
      const endMs = new Date(setup.detected_at).getTime() + 15 * (TF_MS[timeframe] || 900000);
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
      const setupParams = { symbol: "NSE:NIFTY50-INDEX", timeframe, limit: 50 };
      if (statusFilter !== "ALL") setupParams.status = statusFilter;

      const [ovRes, swRes, evRes, zRes, stRes, statRes, qualRes, serRes] = await Promise.all([
        fetchStructureOverview("NSE:NIFTY50-INDEX"),
        fetchSwings("NSE:NIFTY50-INDEX", timeframe, 100),
        fetchStructureEvents("NSE:NIFTY50-INDEX", timeframe, 100),
        fetchMarketZones("NSE:NIFTY50-INDEX", timeframe, 100),
        fetchSetupHistory(setupParams),
        fetchSetupStatistics("NSE:NIFTY50-INDEX", timeframe),
        fetchSetupQuality(),
        fetchTechnicalSeries("NSE:NIFTY50-INDEX", timeframe, 100),
      ]);
      setOverview(ovRes.timeframes || {});
      setSwings(swRes.items || []);
      setEvents(evRes.items || []);
      setZones(zRes.items || []);
      const setupItems = stRes.items || [];
      setSetups(setupItems);
      setSelectedSetup(setupItems[0] || null);
      setStats(statRes);
      setQuality(qualRes);
      setSeries(serRes.items || []);
    } catch (err) {
      setError(err?.message || "Failed to load market structure and setup data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [timeframe, statusFilter]);

  const latestQual = quality?.items?.[0];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h2 className="text-2xl font-bold tracking-tight">Market Structure &amp; Setups</h2>
            <span className="rounded-full border border-sky-500/40 bg-sky-500/10 px-2.5 py-0.5 text-xs font-medium text-sky-300">
              NIFTY 50 · Historical Research
            </span>
          </div>
          <p className="text-sm text-slate-400">
            Causal swings, BOS/CHoCH, liquidity sweeps, zones, FVGs, and 15 intraday research setups.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <TimeframeSelector value={timeframe} onChange={setTimeframe} />
          <select
            aria-label="Setup Status Filter"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
          >
            <option value="ALL">All Statuses</option>
            <option value="CONFIRMED">Confirmed</option>
            <option value="PENDING_CONFIRMATION">Pending</option>
            <option value="INVALIDATED">Invalidated</option>
            <option value="EXPIRED">Expired</option>
            <option value="UNAVAILABLE">Unavailable</option>
          </select>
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

      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-800 bg-slate-900 p-3 text-xs">
        <span className="font-semibold uppercase text-slate-400">Overlays:</span>
        {[
          ["swings", "Swings & HH/HL"],
          ["events", "BOS / CHoCH / Sweeps"],
          ["zones", "Supply/Demand & OB"],
          ["fvg", "FVG"],
          ["levels", "PDH / PDL"],
          ["setups", "Setups"],
        ].map(([key, label]) => (
          <label key={key} className="inline-flex cursor-pointer items-center gap-1.5 text-slate-200">
            <input
              type="checkbox"
              checked={overlays[key]}
              onChange={() => toggleOverlay(key)}
              className="rounded border-slate-600 bg-slate-800"
            />
            {label}
          </label>
        ))}
        {latestQual && (
          <span className="ml-auto rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">
            Quality: {latestQual.quality_audit_status}
          </span>
        )}
      </div>

      {overview && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          {["1d", "1h", "15m", "5m"].map((tf) => {
            const snap = overview[tf];
            return (
              <div key={tf} className="rounded-xl border border-slate-800 bg-slate-900 p-3">
                <div className="text-xs font-semibold uppercase text-slate-400">{tf} Structure</div>
                <div className="mt-1 text-base font-bold text-slate-100">{snap?.structure_state || "UNAVAILABLE"}</div>
                <div className="mt-0.5 text-xs text-slate-400">
                  Zone: {snap?.premium_discount_zone || "UNAVAILABLE"}
                </div>
              </div>
            );
          })}
        </div>
      )}

      <CandlestickChart
        series={series}
        showEma={true}
        showBands={false}
        swings={swings}
        structureEvents={events}
        zones={zones}
        setups={setups}
        selectedSetupId={selectedSetup?.id ?? null}
        overlays={overlays}
      />

      {selectedSetup && (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-sm">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-semibold text-slate-100">
              {selectedSetup.setup_name} ({selectedSetup.direction}) — {selectedSetup.status}
            </span>
            <span className="text-xs text-slate-400">
              Setup v{selectedSetup.setup_version} · Features v{selectedSetup.feature_version} · HTF: {selectedSetup.higher_timeframe_context}
            </span>
          </div>
          {selectedSetup.unavailable_reasons?.length > 0 && (
            <p className="mt-2 text-xs text-amber-300">
              Unavailable: {selectedSetup.unavailable_reasons.join("; ")}
            </p>
          )}
          <ul className="mt-2 list-disc pl-5 text-xs text-slate-300">
            {(selectedSetup.evidence || []).map((ev, i) => (
              <li key={i}>{ev}</li>
            ))}
          </ul>
        </div>
      )}

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
          Detected Intraday Setups ({stats?.total_detected ?? setups.length})
        </h3>
        {setups.length === 0 ? (
          <p className="mt-3 text-sm text-slate-400">No intraday setups found for the selected filters.</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Setup</th>
                  <th className="py-2 pr-4">Direction</th>
                  <th className="py-2 pr-4">Status</th>
                  <th className="py-2 pr-4">HTF Context</th>
                  <th className="py-2">Detected At</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {setups.map((s) => (
                  <tr
                    key={s.id}
                    onClick={() => {
                      setSelectedSetup(s);
                      alignChartToSetup(s);
                    }}
                    className={`cursor-pointer hover:bg-slate-800/40 ${selectedSetup?.id === s.id ? "bg-slate-800/60" : ""}`}
                  >
                    <td className="py-2 pr-4 font-medium">{s.setup_name}</td>
                    <td className="py-2 pr-4">{s.direction}</td>
                    <td className="py-2 pr-4">{s.status}</td>
                    <td className="py-2 pr-4">{s.higher_timeframe_context}</td>
                    <td className="py-2 text-xs text-slate-400">{s.detected_at}</td>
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
