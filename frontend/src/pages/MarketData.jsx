import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Database,
  PlugZap,
  RefreshCw,
  XCircle,
} from "lucide-react";
import {
  fetchCoverage,
  fetchDatasetInventory,
  fetchIngestionJobs,
  fetchInstruments,
  fetchProviderStatus,
  fetchQualityReports,
  fetchQuarantine,
  runDatasetAudit,
  testProviderConnection,
} from "../services/api";

export default function MarketData() {
  const [providerStatus, setProviderStatus] = useState(null);
  const [connectionResult, setConnectionResult] = useState(null);
  const [coverage, setCoverage] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [qualityReports, setQualityReports] = useState([]);
  const [instruments, setInstruments] = useState([]);
  const [inventory, setInventory] = useState([]);
  const [quarantineCount, setQuarantineCount] = useState(0);
  const [auditing, setAuditing] = useState(false);
  const [loading, setLoading] = useState(true);
  const [testingConn, setTestingConn] = useState(false);
  const [error, setError] = useState(null);

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    try {
      const [prov, cov, jobRes, qualRes, instRes, invRes, qRes] = await Promise.all([
        fetchProviderStatus(),
        fetchCoverage(),
        fetchIngestionJobs(10),
        fetchQualityReports(10),
        fetchInstruments(10),
        fetchDatasetInventory(),
        fetchQuarantine(5),
      ]);
      setProviderStatus(prov);
      setCoverage(cov);
      setJobs(jobRes.items || []);
      setQualityReports(qualRes.items || []);
      setInstruments(instRes.items || []);
      setInventory(invRes.items || []);
      setQuarantineCount(qRes.count || 0);
    } catch (err) {
      setError(err?.message || "Failed to load market data overview");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handleTestConnection = async () => {
    setTestingConn(true);
    setConnectionResult(null);
    try {
      const res = await testProviderConnection();
      setConnectionResult(res);
    } catch (err) {
      setConnectionResult({
        connected: false,
        message: err?.response?.data?.detail || err?.message || "Connection test failed",
      });
    } finally {
      setTestingConn(false);
    }
  };

  const summary = coverage?.summary;
  const failedJobs = jobs.filter((j) => j.status === "FAILED");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight">
            Market Data Infrastructure
          </h2>
          <p className="text-sm text-slate-400">
            Provider connectivity, historical coverage, ingestion jobs, and data-quality reports.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={async () => {
              setAuditing(true);
              try {
                await runDatasetAudit();
                await loadAll();
              } finally {
                setAuditing(false);
              }
            }}
            disabled={auditing}
            className="inline-flex items-center gap-2 rounded-lg border border-sky-500/40 bg-sky-500/10 px-3.5 py-2 text-sm font-medium text-sky-300 transition hover:bg-sky-500/20 disabled:opacity-50"
          >
            {auditing ? "Auditing..." : "Audit Local Datasets"}
          </button>

          <button
            type="button"
            onClick={handleTestConnection}
            disabled={testingConn}
            className="inline-flex items-center gap-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3.5 py-2 text-sm font-medium text-emerald-300 transition hover:bg-emerald-500/20 disabled:opacity-50"
          >
            <PlugZap className="h-4 w-4" />
            {testingConn ? "Testing..." : "Test Provider"}
          </button>

          <button
            type="button"
            onClick={loadAll}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-700"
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

      {connectionResult && (
        <div
          className={`flex items-center gap-3 rounded-lg border p-4 text-sm ${connectionResult.connected
              ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200"
              : "border-amber-500/40 bg-amber-500/10 text-amber-200"
            }`}
        >
          {connectionResult.connected ? (
            <CheckCircle2 className="h-5 w-5 shrink-0 text-emerald-400" />
          ) : (
            <AlertTriangle className="h-5 w-5 shrink-0 text-amber-400" />
          )}
          <span>
            {connectionResult.connected
              ? `Connected to ${connectionResult.provider} (${connectionResult.fy_id || "verified"})`
              : connectionResult.message || "Provider disconnected"}
          </span>
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-4">
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
            Selected Provider
          </span>
          <p className="mt-2 text-lg font-semibold uppercase">
            {providerStatus?.provider || "—"}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            {providerStatus?.configured
              ? "Credentials configured"
              : "Disconnected (no credentials)"}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
            Instruments
          </span>
          <p className="mt-2 text-lg font-semibold">
            {summary?.total_instruments ?? 0}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            CE: {summary?.ce_contracts ?? 0} · PE: {summary?.pe_contracts ?? 0}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
            Stored Candles
          </span>
          <p className="mt-2 text-lg font-semibold">
            {summary?.total_candles ?? 0}
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Expiries: {summary?.unique_expiries ?? 0} · Strikes:{" "}
            {summary?.unique_strikes ?? 0}
          </p>
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-medium uppercase tracking-wider">
              Failed Jobs
            </span>
            <Database className="h-4 w-4" />
          </div>
          <p className="mt-2 text-lg font-semibold">{failedJobs.length}</p>
          <p className="mt-1 text-xs text-slate-400">
            Total recent jobs: {jobs.length}
          </p>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Latest Ingestion Jobs
          </h3>
          {jobs.length === 0 ? (
            <p className="mt-3 text-sm text-slate-400">
              No ingestion jobs recorded yet.
            </p>
          ) : (
            <ul className="mt-3 space-y-2 text-sm">
              {jobs.map((job) => (
                <li
                  key={job.id}
                  className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
                >
                  <div>
                    <span className="font-medium text-slate-200">
                      {job.instrument_identifier}
                    </span>{" "}
                    <span className="text-xs text-slate-400">
                      ({job.timeframe})
                    </span>
                  </div>
                  <span className="text-xs font-medium text-slate-300">
                    {job.status} · +{job.records_inserted}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>

        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Data Quality Reports ({qualityReports.length})
          </h3>
          {qualityReports.length === 0 ? (
            <p className="mt-3 text-sm text-slate-400">
              No data-quality reports generated yet.
            </p>
          ) : (
            <ul className="mt-3 space-y-2 text-sm">
              {qualityReports.map((rep) => (
                <li
                  key={rep.id}
                  className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950/60 px-3 py-2"
                >
                  <div>
                    <span className="font-medium text-slate-200">
                      {rep.instrument_identifier}
                    </span>{" "}
                    <span className="text-xs text-slate-400">
                      ({rep.timeframe}) · {rep.total_records} rows
                    </span>
                  </div>
                  <span className="text-xs font-medium text-emerald-300">
                    {rep.validation_status}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
            Audited Dataset Inventory ({inventory.length} files · Quarantined: {quarantineCount})
          </h3>
        </div>
        {inventory.length === 0 ? (
          <p className="mt-3 text-sm text-slate-400">
            Run &ldquo;Audit Local Datasets&rdquo; to inspect CSV &amp; Parquet files.
          </p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">File</th>
                  <th className="py-2 pr-4">Category</th>
                  <th className="py-2 pr-4">Rows</th>
                  <th className="py-2 pr-4">Earliest</th>
                  <th className="py-2">Latest</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {inventory.slice(0, 12).map((item) => (
                  <tr key={item.id}>
                    <td className="py-2 pr-4 font-medium">{item.file_name}</td>
                    <td className="py-2 pr-4">{item.dataset_category}</td>
                    <td className="py-2 pr-4">{item.row_count.toLocaleString()}</td>
                    <td className="py-2 pr-4">{item.earliest_timestamp || "—"}</td>
                    <td className="py-2">{item.latest_timestamp || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
        <h3 className="text-sm font-semibold uppercase tracking-wider text-slate-300">
          Registered Instruments ({instruments.length})
        </h3>
        {instruments.length === 0 ? (
          <p className="mt-3 text-sm text-slate-400">
            No instruments stored in PostgreSQL yet.
          </p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-800 text-xs uppercase text-slate-400">
                <tr>
                  <th className="py-2 pr-4">Symbol</th>
                  <th className="py-2 pr-4">Type</th>
                  <th className="py-2 pr-4">Expiry</th>
                  <th className="py-2 pr-4">Strike</th>
                  <th className="py-2">Provider</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {instruments.map((inst) => (
                  <tr key={inst.id}>
                    <td className="py-2 pr-4 font-medium">{inst.symbol}</td>
                    <td className="py-2 pr-4">
                      {inst.option_type || inst.instrument_type}
                    </td>
                    <td className="py-2 pr-4">{inst.expiry_date || "—"}</td>
                    <td className="py-2 pr-4">{inst.strike_price || "—"}</td>
                    <td className="py-2 uppercase">{inst.provider}</td>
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
