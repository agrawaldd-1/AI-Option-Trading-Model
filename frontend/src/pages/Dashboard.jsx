import { useEffect, useState } from "react";
import { CheckCircle2, Database, RefreshCw, Server, XCircle } from "lucide-react";
import { fetchHealth } from "../services/api";

export default function Dashboard() {
  const [health, setHealth] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);

  const loadHealth = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchHealth();
      setHealth(data);
    } catch (err) {
      setError(err?.message || "Unable to reach backend API");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadHealth();
  }, []);

  const isHealthy = health?.status === "ok" && health?.database === "connected";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight">
            System Foundation Status
          </h2>
          <p className="text-sm text-slate-400">
            Phase 1 infrastructure verification — API, PostgreSQL, and safety locks.
          </p>
        </div>

        <button
          type="button"
          onClick={loadHealth}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-700"
        >
          <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
          Refresh Status
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="flex items-center gap-3 rounded-lg border border-rose-500/40 bg-rose-500/10 p-4 text-sm text-rose-200"
        >
          <XCircle className="h-5 w-5 shrink-0 text-rose-400" />
          <span>Backend unreachable: {error}</span>
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-3">
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-medium uppercase tracking-wider">
              Backend API
            </span>
            <Server className="h-4 w-4" />
          </div>
          <p className="mt-3 flex items-center gap-2 text-lg font-semibold">
            {loading ? (
              <span className="text-slate-400">Checking...</span>
            ) : isHealthy ? (
              <>
                <CheckCircle2 className="h-5 w-5 text-emerald-400" />
                <span className="text-emerald-300">Connected</span>
              </>
            ) : (
              <>
                <XCircle className="h-5 w-5 text-rose-400" />
                <span className="text-rose-300">Unavailable</span>
              </>
            )}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Environment: {health?.environment || "—"}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-medium uppercase tracking-wider">
              PostgreSQL
            </span>
            <Database className="h-4 w-4" />
          </div>
          <p className="mt-3 text-lg font-semibold capitalize">
            {loading ? "Checking..." : health?.database || "unknown"}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Version: {health?.version || "—"}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-medium uppercase tracking-wider">
              Decision Mode
            </span>
          </div>
          <p className="mt-3 text-lg font-semibold text-amber-300">
            NO TRADE (Setup)
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Live Orders:{" "}
            {health?.live_trading_enabled ? "Enabled" : "Disabled"}
          </p>
        </div>
      </div>
    </div>
  );
}
