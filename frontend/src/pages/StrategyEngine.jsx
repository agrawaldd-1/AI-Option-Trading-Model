import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import {
  fetchStrategyDefinitions,
  fetchStrategyHistory,
  fetchStrategyQuality,
  fetchStrategySummary,
} from "../services/strategiesApi";

export default function StrategyEngine() {
  const [strategyFilter, setStrategyFilter] = useState("ALL");
  const [decisionFilter, setDecisionFilter] = useState("ALL");
  const [researchProfile, setResearchProfile] = useState("SPOT_RESEARCH_BASELINE");
  const [asOfTimestamp, setAsOfTimestamp] = useState("");
  const [defs, setDefs] = useState([]);
  const [signals, setSignals] = useState([]);
  const [summary, setSummary] = useState(null);
  const [quality, setQuality] = useState(null);
  const [loading, setLoading] = useState(true);

  const loadAll = async () => {
    setLoading(true);
    try {
      const asOfIso = asOfTimestamp ? new Date(asOfTimestamp).toISOString() : undefined;
      const q = { limit: 100, research_profile: researchProfile };
      if (strategyFilter !== "ALL") q.strategy_name = strategyFilter;
      if (decisionFilter !== "ALL") q.decision = decisionFilter;
      if (asOfIso) q.as_of_timestamp = asOfIso;

      const sumQ = { research_profile: researchProfile };
      if (asOfIso) sumQ.as_of_timestamp = asOfIso;

      const [defRes, histRes, sumRes, qualRes] = await Promise.all([
        fetchStrategyDefinitions(),
        fetchStrategyHistory(q),
        fetchStrategySummary(sumQ),
        fetchStrategyQuality(),
      ]);
      setDefs(defRes.items || []);
      setSignals(histRes.items || []);
      setSummary(sumRes);
      setQuality(qualRes.items?.[0] || null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, [strategyFilter, decisionFilter, researchProfile, asOfTimestamp]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h2 className="text-2xl font-bold tracking-tight">Rule-Based Strategy Engine</h2>
            <span className="rounded-full border border-sky-500/40 bg-sky-500/10 px-2.5 py-0.5 text-xs font-medium text-sky-300">
              Research Decisions Only · Execution Disabled
            </span>
          </div>
          <p className="text-sm text-slate-400">
            Multi-timeframe (1D → 1H → 15M → 5M) rule-based BUY_CE / BUY_PE / NO_TRADE research signals with explainable evidence.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Research Profile Filter"
            value={researchProfile}
            onChange={(e) => setResearchProfile(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
          >
            <option value="SPOT_RESEARCH_BASELINE">SPOT_RESEARCH_BASELINE</option>
            <option value="DERIVATIVES_ENRICHED_RESEARCH">DERIVATIVES_ENRICHED_RESEARCH</option>
          </select>
          <select
            aria-label="Strategy Filter"
            value={strategyFilter}
            onChange={(e) => setStrategyFilter(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
          >
            <option value="ALL">All Strategies</option>
            {defs.map((d) => (
              <option key={d.strategy_name} value={d.strategy_name}>
                {d.strategy_name}
              </option>
            ))}
          </select>
          <select
            aria-label="Decision Filter"
            value={decisionFilter}
            onChange={(e) => setDecisionFilter(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
          >
            <option value="ALL">All Decisions</option>
            <option value="BUY_CE">BUY_CE</option>
            <option value="BUY_PE">BUY_PE</option>
            <option value="NO_TRADE">NO_TRADE</option>
          </select>
          <input
            type="datetime-local"
            aria-label="Strategy As-Of Timestamp"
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

      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Total Research Signals</div>
          <div className="mt-1 text-lg font-bold">{summary?.total_signals ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">BUY_CE Candidates</div>
          <div className="mt-1 text-lg font-bold text-emerald-400">{summary?.by_decision?.BUY_CE ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">BUY_PE Candidates</div>
          <div className="mt-1 text-lg font-bold text-rose-400">{summary?.by_decision?.BUY_PE ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">NO_TRADE Evaluations</div>
          <div className="mt-1 text-lg font-bold text-slate-300">{summary?.by_decision?.NO_TRADE ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Quality Audit</div>
          <div className="mt-1 text-lg font-bold text-sky-300">{quality?.quality_audit_status || "PENDING"}</div>
        </div>
      </div>

      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 bg-slate-950/60 text-slate-400">
            <tr>
              <th className="px-3 py-2">Available At</th>
              <th className="px-3 py-2">Strategy</th>
              <th className="px-3 py-2">Decision</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">1D / 1H / Vol</th>
              <th className="px-3 py-2">Evidence</th>
            </tr>
          </thead>
          <tbody>
            {signals.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-slate-400">
                  No research signals found for the selected filters.
                </td>
              </tr>
            )}
            {signals.map((s) => (
              <tr key={s.signal_uid} className="border-b border-slate-800/50">
                <td className="px-3 py-1.5">{s.available_at}</td>
                <td className="px-3 py-1.5 font-medium">{s.strategy_name}</td>
                <td className={`px-3 py-1.5 font-bold ${s.decision === "BUY_CE" ? "text-emerald-400" : s.decision === "BUY_PE" ? "text-rose-400" : "text-slate-400"}`}>
                  {s.decision}
                </td>
                <td className="px-3 py-1.5">{s.lifecycle_status}</td>
                <td className="px-3 py-1.5">{s.daily_trend} / {s.htf_bias} / {s.volatility_regime}</td>
                <td className="px-3 py-1.5 text-slate-300">
                  {s.supporting_evidence?.slice(0, 3).join(", ") || s.rejection_reasons?.join(", ")}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
