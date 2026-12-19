import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import TimeframeSelector from "../components/technical-analysis/TimeframeSelector";
import {
  fetchEventsRisk,
  fetchMarketContextSnapshot,
  fetchNewsArticles,
  fetchNewsCoverage,
  fetchNewsProvidersStatus,
  fetchUpcomingEvents,
  fetchVolatilityHistory,
  fetchVolatilityOverview,
  fetchVolatilityRegime,
} from "../services/intelligenceApi";

const fmtPct = (v) => (v === null || v === undefined ? "—" : `${(Number(v) * 100).toFixed(2)}%`);
const fmtNum = (v, d = 2) => (v === null || v === undefined ? "—" : Number(v).toFixed(d));

export default function MarketIntelligence() {
  const [timeframe, setTimeframe] = useState("1d");
  const [asOfTimestamp, setAsOfTimestamp] = useState("");
  const [overview, setOverview] = useState(null);
  const [regime, setRegime] = useState(null);
  const [history, setHistory] = useState([]);
  const [context, setContext] = useState(null);
  const [newsCov, setNewsCov] = useState(null);
  const [newsProv, setNewsProv] = useState([]);
  const [articles, setArticles] = useState([]);
  const [events, setEvents] = useState([]);
  const [eventRisk, setEventRisk] = useState(null);
  const [loading, setLoading] = useState(true);

  const loadAll = async () => {
    setLoading(true);
    try {
      const asOfIso = asOfTimestamp ? new Date(asOfTimestamp).toISOString() : undefined;
      const q = { timeframe };
      if (asOfIso) q.as_of_timestamp = asOfIso;

      const [ovRes, regRes, histRes, ctxRes, ncRes, npRes, artRes, evRes, erRes] = await Promise.all([
        fetchVolatilityOverview(q),
        fetchVolatilityRegime(q),
        fetchVolatilityHistory({ ...q, limit: 60 }),
        fetchMarketContextSnapshot(q),
        fetchNewsCoverage(),
        fetchNewsProvidersStatus(),
        fetchNewsArticles(asOfIso ? { as_of_timestamp: asOfIso } : {}),
        fetchUpcomingEvents(asOfIso ? { as_of_timestamp: asOfIso } : {}),
        fetchEventsRisk(asOfIso ? { as_of_timestamp: asOfIso } : {}),
      ]);

      setOverview(ovRes.item);
      setRegime(regRes.item);
      setHistory(histRes.items || []);
      setContext(ctxRes.item);
      setNewsCov(ncRes);
      setNewsProv(npRes.providers || []);
      setArticles(artRes.items || []);
      setEvents(evRes.items || []);
      setEventRisk(erRes);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [timeframe, asOfTimestamp]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h2 className="text-2xl font-bold tracking-tight">Volatility &amp; Market Intelligence</h2>
            <span className="rounded-full border border-sky-500/40 bg-sky-500/10 px-2.5 py-0.5 text-xs font-medium text-sky-300">
              NIFTY · Historical / Offline Mode
            </span>
          </div>
          <p className="text-sm text-slate-400">
            India VIX, NIFTY realized volatility, Phase 8.1 IV/RV, causal regime classification, news &amp; event risk.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <TimeframeSelector value={timeframe} onChange={setTimeframe} />
          <input
            type="datetime-local"
            aria-label="Intelligence As-Of Timestamp"
            value={asOfTimestamp}
            onChange={(e) => setAsOfTimestamp(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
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

      {/* Volatility KPI Cards */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">India VIX</div>
          <div className="mt-1 text-lg font-bold">{fmtNum(overview?.vix_value)}</div>
          <div className="text-xs text-slate-400">Trend: {overview?.vix_trend || "UNKNOWN"}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Realized Volatility</div>
          <div className="mt-1 text-lg font-bold">{fmtPct(overview?.realized_volatility)}</div>
          <div className="text-xs text-slate-400">Expected Move: {fmtNum(overview?.expected_move_points, 0)} pts</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">ATM IV / IV-RV Ratio</div>
          <div className="mt-1 text-lg font-bold text-sky-300">
            {fmtPct(overview?.atm_iv)} / {fmtNum(overview?.iv_rv_ratio)}
          </div>
          <div className="text-xs text-slate-400">{overview?.iv_rv_classification || "UNAVAILABLE"}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Volatility Regime</div>
          <div className="mt-1 text-lg font-bold text-amber-300">
            {context?.volatility_regime || overview?.volatility_regime || "UNCERTAIN"}
          </div>
          <div className="text-xs text-slate-400">Quality: {context?.data_quality || "INCOMPLETE"}</div>
        </div>
      </div>

      {/* Market Context & Evidence */}
      <div className="grid gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-4 space-y-2 text-xs">
          <h3 className="text-sm font-semibold text-slate-100">Regime Evidence &amp; Context</h3>
          <div>Supporting: {regime?.supporting_evidence?.join(", ") || "Awaiting valid observation"}</div>
          <div>Conflicting: {regime?.conflicting_evidence?.length ? regime.conflicting_evidence.join(", ") : "None"}</div>
          <div>Unavailable Features: {context?.unavailable_features?.join(", ") || "None"}</div>
          <div>
            News Sentiment: <span className="font-semibold">{context?.news_sentiment || "UNKNOWN"}</span> · Event Risk:{" "}
            <span className="font-semibold">{context?.event_risk || "UNKNOWN"}</span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900 p-4 space-y-2 text-xs">
          <h3 className="text-sm font-semibold text-slate-100">News &amp; Economic Event Coverage</h3>
          <div>
            News Status: <span className="font-semibold text-amber-300">{newsCov?.status || "HISTORICAL_NEWS_UNAVAILABLE"}</span> ({newsCov?.total_articles ?? 0} articles)
          </div>
          <div>
            Event Risk Status: <span className="font-semibold text-amber-300">{eventRisk?.coverage_status || "ECONOMIC_EVENT_COVERAGE_UNKNOWN"}</span> ({events.length} upcoming)
          </div>
          {newsProv.map((p, i) => (
            <div key={i} className="text-slate-400">
              Provider {p.provider_name}: {p.status}
            </div>
          ))}
          {articles.length === 0 && (
            <p className="text-slate-400">
              No verified external financial news feed is enabled. Sentiment remains UNKNOWN rather than fabricated.
            </p>
          )}
        </div>
      </div>

      {/* Recent Volatility History Table */}
      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 bg-slate-950/60 text-slate-400">
            <tr>
              <th className="px-3 py-2">Timestamp</th>
              <th className="px-3 py-2">VIX</th>
              <th className="px-3 py-2">Realized Vol</th>
              <th className="px-3 py-2">ATM IV</th>
              <th className="px-3 py-2">IV/RV</th>
              <th className="px-3 py-2">Regime</th>
            </tr>
          </thead>
          <tbody>
            {history.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-4 text-center text-slate-400">
                  No volatility history available for the selected filters.
                </td>
              </tr>
            )}
            {history.slice(-15).reverse().map((row, idx) => (
              <tr key={idx} className="border-b border-slate-800/50">
                <td className="px-3 py-1.5">{row.timestamp}</td>
                <td className="px-3 py-1.5">{fmtNum(row.vix_value)}</td>
                <td className="px-3 py-1.5">{fmtPct(row.realized_volatility)}</td>
                <td className="px-3 py-1.5">{fmtPct(row.atm_iv)}</td>
                <td className="px-3 py-1.5">{fmtNum(row.iv_rv_ratio)}</td>
                <td className="px-3 py-1.5 text-amber-300">{row.volatility_regime}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
