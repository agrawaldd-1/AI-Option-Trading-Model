import { useEffect, useState } from "react";
import { RefreshCw, XCircle } from "lucide-react";
import CandlestickChart from "../components/technical-analysis/CandlestickChart";
import IndicatorSummary from "../components/technical-analysis/IndicatorSummary";
import TechnicalDetailPanels from "../components/technical-analysis/TechnicalDetailPanels";
import TimeframeSelector from "../components/technical-analysis/TimeframeSelector";
import { fetchFeatureCoverage, fetchFeatureJobs } from "../services/featuresApi";
import {
  fetchMarketBreadth,
  fetchMarketStructure,
  fetchPriceLevels,
  fetchTechnicalSeries,
  fetchTechnicalSnapshot,
} from "../services/technicalAnalysisApi";

const INSTRUMENTS = [
  { symbol: "NSE:NIFTY50-INDEX", label: "NIFTY 50 Index" },
  { symbol: "NSE:INDIAVIX", label: "India VIX" },
];

export default function TechnicalAnalysis() {
  const [symbol, setSymbol] = useState("NSE:NIFTY50-INDEX");
  const [timeframe, setTimeframe] = useState("5m");
  const [showEma, setShowEma] = useState(true);
  const [showBands, setShowBands] = useState(false);

  const [snapshot, setSnapshot] = useState(null);
  const [series, setSeries] = useState([]);
  const [levels, setLevels] = useState(null);
  const [structure, setStructure] = useState(null);
  const [breadth, setBreadth] = useState(null);
  const [coverage, setCoverage] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [snap, ser, lvl, str, br, cov, jbs] = await Promise.all([
        fetchTechnicalSnapshot(symbol, timeframe),
        fetchTechnicalSeries(symbol, timeframe, 120),
        fetchPriceLevels(symbol, timeframe),
        fetchMarketStructure(symbol, timeframe),
        fetchMarketBreadth(30),
        fetchFeatureCoverage(),
        fetchFeatureJobs(10),
      ]);
      setSnapshot(snap);
      setSeries(ser.items || []);
      setLevels(lvl);
      setStructure(str);
      setBreadth(br);
      setCoverage(cov);
      setJobs(jbs.items || []);
    } catch (err) {
      setError(err?.message || "Failed to load technical analysis data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [symbol, timeframe]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h2 className="text-2xl font-bold tracking-tight">Technical Analysis</h2>
            <span className="rounded-full border border-sky-500/40 bg-sky-500/10 px-2.5 py-0.5 text-xs font-medium text-sky-300">
              Historical / Offline Mode
            </span>
          </div>
          <p className="text-sm text-slate-400">
            Causal indicators, market structure, price levels, and feature-store coverage (no trading signals).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Instrument"
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-slate-200"
          >
            {INSTRUMENTS.map((inst) => (
              <option key={inst.symbol} value={inst.symbol}>
                {inst.label}
              </option>
            ))}
          </select>

          <TimeframeSelector value={timeframe} onChange={setTimeframe} />

          <label className="inline-flex items-center gap-1.5 text-xs text-slate-300">
            <input type="checkbox" checked={showEma} onChange={(e) => setShowEma(e.target.checked)} />
            EMA 5/21
          </label>
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-300">
            <input type="checkbox" checked={showBands} onChange={(e) => setShowBands(e.target.checked)} />
            Bollinger
          </label>

          <button
            type="button"
            onClick={loadData}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm font-medium text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-center gap-3 rounded-lg border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-200"
        >
          <XCircle className="h-5 w-5 shrink-0 text-rose-400" />
          <span>{error}</span>
        </div>
      )}

      <IndicatorSummary snapshot={snapshot} />
      <CandlestickChart series={series} showEma={showEma} showBands={showBands} />
      <TechnicalDetailPanels
        snapshot={snapshot}
        levels={levels}
        structure={structure}
        breadth={breadth}
        coverage={coverage}
        jobs={jobs}
      />
    </div>
  );
}
