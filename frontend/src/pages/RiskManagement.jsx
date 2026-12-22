import { useEffect, useState } from "react";
import {
  evaluateSyntheticRisk,
  fetchRiskCapital,
  fetchRiskEvaluations,
  fetchRiskExposure,
  fetchRiskKillSwitch,
  fetchRiskLimits,
  fetchRiskProposals,
  fetchRiskStatistics,
  fetchRiskStatus,
  haltKillSwitch,
  resetKillSwitch,
} from "../services/api";

export default function RiskManagement() {
  const [status, setStatus] = useState(null);
  const [capital, setCapital] = useState(null);
  const [limits, setLimits] = useState(null);
  const [exposure, setExposure] = useState(null);
  const [killSwitch, setKillSwitch] = useState(null);
  const [evaluations, setEvaluations] = useState([]);
  const [proposals, setProposals] = useState([]);
  const [stats, setStats] = useState(null);
  const [authToken, setAuthToken] = useState("");
  const [calcResult, setCalcResult] = useState(null);
  const [errorMsg, setErrorMsg] = useState("");

  const [entryPrice, setEntryPrice] = useState("150");
  const [lotSize, setLotSize] = useState("75");
  const [spotPrice, setSpotPrice] = useState("24000");

  async function loadAll() {
    try {
      const [s, c, l, ex, ks, ev, pr, st] = await Promise.all([
        fetchRiskStatus(),
        fetchRiskCapital(),
        fetchRiskLimits(),
        fetchRiskExposure(),
        fetchRiskKillSwitch(),
        fetchRiskEvaluations(20),
        fetchRiskProposals(20),
        fetchRiskStatistics(),
      ]);
      setStatus(s);
      setCapital(c);
      setLimits(l);
      setExposure(ex);
      setKillSwitch(ks);
      setEvaluations(ev.items || []);
      setProposals(pr.items || []);
      setStats(st);
    } catch (err) {
      setErrorMsg(err?.message || "Failed to load risk management state");
    }
  }

  useEffect(() => {
    loadAll();
  }, []);

  async function handleRunSyntheticCalculator(e) {
    e.preventDefault();
    setErrorMsg("");
    try {
      const px = Number(entryPrice) || 150;
      const nowIso = "2026-11-09T09:00:00+00:00";
      const avIso = "2026-11-09T09:05:00+00:00";
      const payload = {
        mode: "SYNTHETIC_DIAGNOSTIC",
        account_uid: "SIM_RESEARCH_DEFAULT",
        as_of_timestamp: avIso,
        decision_timestamp: nowIso,
        available_at: avIso,
        strategy_name: "ORB_BREAKOUT",
        strategy_direction: "BUY_CE",
        source_episode_key: `SYNTH_UI_${Date.now()}`,
        ml_decision: {
          model_uid: "full_99_baseline_control_binary_lr_906a5473",
          policy_version: "11d5.1.0",
          horizon_minutes: 15,
          decision: "ALLOW_RESEARCH_SIGNAL",
          raw_movement_score: 0.42,
          execution_authorized: false,
        },
        contract: {
          contract_symbol: "NIFTY_SYNTH_24000CE",
          option_type: "CE",
          strike_price: 24000,
          expiry_date: "2026-11-12",
          ltp: px,
          bid: px - 0.5,
          ask: px + 0.5,
          volume: 50000,
          open_interest: 250000,
          lot_size: Number(lotSize) || 75,
          lot_size_verified: true,
          quote_timestamp: avIso,
          is_eod_only: false,
          data_quality_status: "VALID",
        },
        spot_context: {
          spot_price: Number(spotPrice) || 24000,
          atr_5m: 25.0,
          delta_estimate: 0.5,
          data_quality_status: "VALID",
        },
      };
      const res = await evaluateSyntheticRisk(payload, authToken);
      setCalcResult(res);
      await loadAll();
    } catch (err) {
      setErrorMsg(err?.response?.data?.detail || err?.message || "Evaluation failed");
    }
  }

  async function handleKillSwitch(action) {
    setErrorMsg("");
    try {
      if (action === "HALT") {
        await haltKillSwitch(
          { account_uid: "SIM_RESEARCH_DEFAULT", state: "MANUAL_HALT", reason: "Operator manual halt", authorized_by: "OWNER" },
          authToken
        );
      } else {
        await resetKillSwitch(
          { account_uid: "SIM_RESEARCH_DEFAULT", reason: "Authorized operator reset", authorized_by: "OWNER" },
          authToken
        );
      }
      await loadAll();
    } catch (err) {
      setErrorMsg(err?.response?.data?.detail || err?.message || "Kill switch action failed");
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <div>
          <h2 className="text-2xl font-bold text-white">Risk Management &amp; Capital Protection</h2>
          <p className="text-sm text-slate-400">
            Phase 12 Simulated Research Engine — Capital, Sizing, Stop-Loss, Net R:R &amp; Kill-Switch Controls
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <span className="rounded bg-amber-950/70 px-2.5 py-1 font-medium text-amber-300 border border-amber-700/50">
            RESEARCH_ONLY (Execution Disabled)
          </span>
          <span className="rounded bg-slate-800 px-2.5 py-1 font-medium text-slate-300">
            Config v{status?.config_version || "1.0.0"}
          </span>
          <span className="rounded bg-slate-800 px-2.5 py-1 font-medium text-emerald-300">
            Kill Switch: {killSwitch?.state || "LOADING"}
          </span>
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-rose-700/60 bg-rose-950/50 p-3 text-sm text-rose-200">
          {errorMsg}
        </div>
      )}

      {/* Capital, Limits, Exposure Overview */}
      <div className="grid gap-4 md:grid-cols-4">
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Simulated Total Equity</div>
          <div className="mt-1 text-xl font-semibold text-white">
            INR {capital?.budget?.total_equity?.toLocaleString() ?? "N/A"}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Available Cash: INR {capital?.budget?.available_cash?.toLocaleString() ?? "N/A"}
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Available Risk Budget</div>
          <div className="mt-1 text-xl font-semibold text-emerald-300">
            INR {capital?.budget?.effective_risk_budget_inr?.toLocaleString() ?? "N/A"}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Per-Trade Cap: INR {capital?.budget?.per_trade_risk_budget_inr?.toLocaleString() ?? "N/A"}
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Daily Loss &amp; Drawdown</div>
          <div className="mt-1 text-xl font-semibold text-white">
            {((limits?.daily_loss_utilization_pct || 0) * 100).toFixed(2)}% Daily Used
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Current Drawdown: {((limits?.current_drawdown_pct || 0) * 100).toFixed(2)}%
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Open Exposure</div>
          <div className="mt-1 text-xl font-semibold text-white">
            {exposure?.open_positions_count ?? 0} / {exposure?.max_open_positions ?? 2} Positions
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Used Capital: INR {exposure?.used_capital?.toLocaleString() ?? 0}
          </div>
        </div>
      </div>

      {/* Kill Switch & Synthetic Calculator */}
      <div className="grid gap-6 md:grid-cols-2">
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <h3 className="text-base font-semibold text-white">Emergency Kill-Switch Controls</h3>
          <p className="text-xs text-slate-400">
            Current State: <strong className="text-emerald-300">{killSwitch?.state || "ACTIVE"}</strong> — {killSwitch?.reason || ""}
          </p>
          <input
            type="password"
            placeholder="Authorized X-Risk-Auth-Token"
            value={authToken}
            onChange={(e) => setAuthToken(e.target.value)}
            className="w-full rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
          />
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => handleKillSwitch("HALT")}
              className="rounded bg-rose-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-600"
            >
              Trigger Manual Halt
            </button>
            <button
              type="button"
              onClick={() => handleKillSwitch("RESET")}
              className="rounded bg-emerald-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-600"
            >
              Authorized Reset
            </button>
          </div>
        </div>

        <form onSubmit={handleRunSyntheticCalculator} className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-base font-semibold text-white">Synthetic Position Sizing &amp; Risk Calculator</h3>
            <span className="rounded bg-indigo-950 px-2 py-0.5 text-[11px] text-indigo-300 border border-indigo-700/50">
              SYNTHETIC_FIXTURE
            </span>
          </div>
          <div className="grid grid-cols-3 gap-2 text-xs">
            <label className="space-y-1">
              <span className="text-slate-400">Option Premium</span>
              <input value={entryPrice} onChange={(e) => setEntryPrice(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">Verified Lot Size</span>
              <input value={lotSize} onChange={(e) => setLotSize(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white" />
            </label>
            <label className="space-y-1">
              <span className="text-slate-400">NIFTY Spot</span>
              <input value={spotPrice} onChange={(e) => setSpotPrice(e.target.value)} className="w-full rounded border border-slate-700 bg-slate-950 px-2 py-1 text-white" />
            </label>
          </div>
          <button type="submit" className="rounded bg-sky-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-600">
            Evaluate Synthetic Proposal
          </button>
          {calcResult && (
            <div className="rounded border border-slate-800 bg-slate-950 p-2 text-xs text-slate-300">
              Decision: <strong>{calcResult.risk_decision}</strong> | Lots: <strong>{calcResult.permissible_lots}</strong> | Net R:R:{" "}
              <strong>{calcResult.net_risk_reward ?? "N/A"}</strong>
              {calcResult.rejection_reasons?.length > 0 && (
                <div className="mt-1 text-rose-300">Reasons: {calcResult.rejection_reasons.join(", ")}</div>
              )}
            </div>
          )}
        </form>
      </div>

      {/* Historical Replay & Audit Statistics */}
      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-base font-semibold text-white">Historical Risk Replay &amp; Audit Summary</h3>
          <span className="text-xs text-slate-400">
            Evaluations: {stats?.total_evaluations ?? 0} | Approved: {stats?.approved_count ?? 0} | Rejected: {stats?.rejected_count ?? 0}
          </span>
        </div>
        <p className="text-xs text-slate-400">
          Historical intraday option quotes, bid-ask spreads, and verified historical lot sizes are UNAVAILABLE in offline EOD data.
        </p>
        {proposals.length > 0 && (
          <div className="text-xs text-emerald-300">
            Latest Research Proposal: {proposals[0].contract_symbol} ({proposals[0].lots} lots, Net R:R {proposals[0].net_risk_reward}, Charges INR {proposals[0].estimated_charges_inr})
          </div>
        )}
        {evaluations.length > 0 && (
          <div className="max-h-48 overflow-auto text-xs">
            <table className="w-full text-left">
              <thead className="text-slate-400 border-b border-slate-800">
                <tr>
                  <th className="py-1">Mode</th>
                  <th className="py-1">Strategy</th>
                  <th className="py-1">Decision</th>
                  <th className="py-1">Reasons</th>
                </tr>
              </thead>
              <tbody>
                {evaluations.slice(0, 10).map((ev) => (
                  <tr key={ev.evaluation_uid} className="border-b border-slate-800/60">
                    <td className="py-1 text-slate-300">{ev.mode}</td>
                    <td className="py-1 text-slate-300">{ev.strategy_name || ev.strategy_direction}</td>
                    <td className="py-1 font-medium text-white">{ev.risk_decision}</td>
                    <td className="py-1 text-slate-400">{(ev.rejection_reasons || []).join(", ") || "APPROVED"}</td>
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
