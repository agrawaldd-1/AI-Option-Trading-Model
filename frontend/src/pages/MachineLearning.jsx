import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import {
  fetchLatestMLPrediction,
  fetchMLDatasets,
  fetchMLModels,
  fetchMLStatus,
} from "../services/mlApi";

export default function MachineLearning() {
  const [status, setStatus] = useState(null);
  const [datasets, setDatasets] = useState([]);
  const [models, setModels] = useState([]);
  const [latestPred, setLatestPred] = useState(null);
  const [loading, setLoading] = useState(true);

  const loadAll = async () => {
    setLoading(true);
    try {
      const [stRes, dsRes, mRes, predRes] = await Promise.all([
        fetchMLStatus(),
        fetchMLDatasets(),
        fetchMLModels(),
        fetchLatestMLPrediction(15),
      ]);
      setStatus(stRes);
      setDatasets(dsRes.items || []);
      setModels(mRes.items || []);
      setLatestPred(predRes);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h2 className="text-2xl font-bold tracking-tight">Machine Learning Pipeline</h2>
            <span className="rounded-full border border-amber-500/40 bg-amber-500/10 px-2.5 py-0.5 text-xs font-medium text-amber-300">
              {status?.production_approved
                ? "Production Approved"
                : status?.model_status === "RESEARCH_CANDIDATE" || status?.model_status === "APPROVED_FOR_RESEARCH"
                  ? "RESEARCH CANDIDATE · NOT PRODUCTION APPROVED"
                  : "NOT TRAINED · Colab Pending"}
            </span>
          </div>
          <p className="text-sm text-slate-400">
            Causal point-in-time NIFTY datasets (Phase 11A), Google Colab training manifests (Phase 11B), and local inference status (Phase 11C).
          </p>
        </div>

        <button
          type="button"
          onClick={loadAll}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200 hover:bg-slate-700"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
          Refresh
        </button>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Model Status</div>
          <div className="mt-1 text-lg font-bold text-amber-300">{latestPred?.model_status || status?.model_status || "NOT_TRAINED"}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Exported Datasets</div>
          <div className="mt-1 text-lg font-bold">{datasets.length}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Registered Models</div>
          <div className="mt-1 text-lg font-bold">{models.length}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Calibrated Probabilities (15m)</div>
          <div className="mt-1 text-sm font-medium text-slate-300">
            {latestPred?.probability_move != null
              ? `MOVE ${(latestPred.probability_move * 100).toFixed(1)}% / SIDEWAYS ${((latestPred.probability_sideways ?? 1 - latestPred.probability_move) * 100).toFixed(1)}%`
              : latestPred?.probability_up == null
                ? "UNAVAILABLE (NOT TRAINED)"
                : `UP ${(latestPred.probability_up * 100).toFixed(1)}% / DOWN ${(latestPred.probability_down * 100).toFixed(1)}%`}
          </div>
        </div>
      </div>

      {status?.parity_11c2 && (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-xs">
          <div className="font-semibold text-slate-200">
            Phase 11C.2 Research Verification ({status.primary_model_uid}) · {status.holdout_status}
          </div>
          <div className="mt-1 text-slate-400">
            Model Parity Max Error: {status.parity_11c2.max_model_prob_abs_error} · Feature Parity Max Diff: {status.parity_11c2.max_feature_abs_diff} · OOF Ledger Coverage: {status.oof_strategy_11c2?.ledger_join_coverage} / {status.oof_strategy_11c2?.oof_99_rows}
          </div>
        </div>
      )}

      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-slate-800 bg-slate-950/60 text-slate-400">
            <tr>
              <th className="px-3 py-2">Dataset UID</th>
              <th className="px-3 py-2">Profile</th>
              <th className="px-3 py-2">Horizon</th>
              <th className="px-3 py-2">Features</th>
              <th className="px-3 py-2">Accepted / Rejected</th>
              <th className="px-3 py-2">Content Hash</th>
            </tr>
          </thead>
          <tbody>
            {datasets.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-slate-400">
                  No ML datasets exported yet. Run export_ml_dataset.py to prepare Phase 11A Parquet splits.
                </td>
              </tr>
            )}
            {datasets.map((d) => (
              <tr key={d.id} className="border-b border-slate-800/50">
                <td className="px-3 py-1.5 font-medium">{d.dataset_uid}</td>
                <td className="px-3 py-1.5">{d.research_profile}</td>
                <td className="px-3 py-1.5">{d.horizon_name}</td>
                <td className="px-3 py-1.5">{d.feature_count}</td>
                <td className="px-3 py-1.5">{d.accepted_rows} / {d.rejected_rows}</td>
                <td className="px-3 py-1.5 font-mono text-slate-300">{d.content_hash}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
