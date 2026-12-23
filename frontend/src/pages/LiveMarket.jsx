import { useEffect, useState } from "react";
import {
  disconnectFyersBroker,
  fetchBrokerStatus,
  fetchFyersLoginUrl,
  fetchLiveDataCoverage,
  fetchLiveIngestionJobs,
  fetchLiveStatus,
} from "../services/api";

export default function LiveMarket() {
  const [broker, setBroker] = useState(null);
  const [live, setLive] = useState(null);
  const [coverage, setCoverage] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [authToken, setAuthToken] = useState("");
  const [msg, setMsg] = useState("");

  async function load() {
    const [b, l, c, j] = await Promise.all([
      fetchBrokerStatus(),
      fetchLiveStatus(),
      fetchLiveDataCoverage(),
      fetchLiveIngestionJobs(10),
    ]);
    setBroker(b);
    setLive(l);
    setCoverage(c);
    setJobs(j.items || []);
  }

  useEffect(() => {
    load();
  }, []);

  async function handleConnectFyers() {
    setMsg("");
    try {
      const res = await fetchFyersLoginUrl(authToken);
      if (res.login_url) {
        setMsg(`Open FYERS Login URL: ${res.login_url}`);
      } else {
        setMsg(res.reason || "FYERS credentials not configured in .env");
      }
    } catch (err) {
      setMsg(err?.response?.data?.detail || err?.message || "Failed to generate login URL");
    }
  }

  async function handleDisconnect() {
    setMsg("");
    try {
      await disconnectFyersBroker(authToken);
      await load();
      setMsg("Disconnected FYERS session.");
    } catch (err) {
      setMsg(err?.response?.data?.detail || err?.message || "Disconnect failed");
    }
  }

  const feed = live?.feed_health;
  const holdout = live?.holdout_collection;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <div>
          <h2 className="text-2xl font-bold text-white">FYERS &amp; Live Market Data</h2>
          <p className="text-sm text-slate-400">
            Phase 14 Read-Only Market Data Integration, Option Quote Recorder &amp; Holdout Collection
          </p>
        </div>
        <div className="flex flex-wrap gap-2 text-xs">
          <span className="rounded bg-amber-950/70 px-2.5 py-1 font-medium text-amber-300 border border-amber-700/50">
            MARKET_DATA_ONLY (Orders Disabled)
          </span>
          <span className="rounded bg-slate-800 px-2.5 py-1 font-medium text-slate-300">
            FYERS: {broker?.session_status || "DISCONNECTED"}
          </span>
          <span className="rounded bg-slate-800 px-2.5 py-1 font-medium text-slate-300">
            Market: {feed?.market_session?.session_state || "CLOSED"}
          </span>
        </div>
      </div>

      {msg && <div className="rounded border border-sky-700/50 bg-sky-950/40 p-3 text-xs text-sky-200">{msg}</div>}

      <div className="grid gap-4 md:grid-cols-4">
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">FYERS Connection</div>
          <div className="mt-1 text-lg font-semibold text-white">
            {broker?.authenticated ? "AUTHENTICATED" : "DISCONNECTED"}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Creds: {broker?.credentials_configured ? "YES" : "NO"} | Token: {broker?.token_present ? "YES" : "NO"} | REST:{" "}
            {broker?.connectivity_verified ? "VERIFIED" : "UNVERIFIED"}
          </div>
          <div className="mt-1 text-xs text-slate-400">Plan: {broker?.plan_tier || "STANDARD"}</div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">WebSocket Feed Health</div>
          <div className="mt-1 text-lg font-semibold text-white">{feed?.feed_status || "DISCONNECTED"}</div>
          <div className="mt-1 text-xs text-slate-400">
            Freshness: {feed?.freshness_status || "NO_DATA"} | Delay:{" "}
            {feed?.delay_seconds != null ? `${feed.delay_seconds}s` : "UNAVAILABLE"}
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Intraday Option Quotes</div>
          <div className="mt-1 text-lg font-semibold text-white">
            {coverage?.intraday_executable_option_quotes_count ?? 0}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            Expired F&amp;O Quota: {broker?.expired_fo_quota?.remaining_today ?? 10} / {broker?.expired_fo_quota?.daily_limit ?? 10}
          </div>
        </div>
        <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
          <div className="text-xs text-slate-400">Independent Holdout Sessions</div>
          <div className="mt-1 text-lg font-semibold text-white">
            {holdout?.eligible_sessions_available ?? 0} / {holdout?.min_required_sessions ?? 60}
          </div>
          <div className="mt-1 text-xs text-slate-400">{holdout?.holdout_status || "INDEPENDENT_HOLDOUT_PENDING"}</div>
        </div>
      </div>

      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 space-y-3">
        <h3 className="text-base font-semibold text-white">Connect FYERS (Read-Only OAuth v3)</h3>
        <input
          type="password"
          placeholder="Operator X-Risk-Auth-Token"
          value={authToken}
          onChange={(e) => setAuthToken(e.target.value)}
          className="w-full max-w-md rounded border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-white"
        />
        <div className="flex gap-2">
          <button type="button" onClick={handleConnectFyers} className="rounded bg-sky-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-600">
            Generate FYERS Login URL
          </button>
          <button type="button" onClick={handleDisconnect} className="rounded bg-rose-700 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-600">
            Disconnect Session
          </button>
        </div>
      </div>

      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 space-y-2">
        <h3 className="text-base font-semibold text-white">Causal Live Strategy &amp; Frozen ML Shadow Inference</h3>
        <div className="grid gap-3 md:grid-cols-4 text-xs">
          <div>
            <span className="text-slate-400">Shadow Pipeline:</span>{" "}
            <span className="text-white font-medium">
              {live?.live_pipeline?.live_pipeline_inference_enabled ? "ENABLED (RESEARCH_ONLY)" : "DISABLED_BY_SAFETY_LOCK"}
            </span>
          </div>
          <div>
            <span className="text-slate-400">Original Strategy (v1.0.3):</span>{" "}
            <span className="text-white font-medium">
              {live?.live_pipeline?.latest_strategy
                ? `${live.live_pipeline.latest_strategy.decision} (${live.live_pipeline.latest_strategy.strategy_name})`
                : "UNAVAILABLE"}
            </span>
          </div>
          <div>
            <span className="text-slate-400">Frozen ML Score (11d5.1.0):</span>{" "}
            <span className="text-white font-medium">
              {live?.live_pipeline?.latest_shadow_ml?.raw_movement_score != null
                ? Number(live.live_pipeline.latest_shadow_ml.raw_movement_score).toFixed(6)
                : "UNAVAILABLE"}
            </span>
          </div>
          <div>
            <span className="text-slate-400">ML Filter Decision:</span>{" "}
            <span className="text-white font-medium">
              {live?.live_pipeline?.latest_shadow_ml?.decision || "UNAVAILABLE"}
            </span>
          </div>
        </div>
        <div className="text-xs text-slate-400">
          Token Expiry: {broker?.expires_at || "N/A"} | Rejection Reasons:{" "}
          {live?.live_pipeline?.latest_shadow_ml?.rejection_reasons?.join(", ") || "NONE"}
        </div>
      </div>

      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4 space-y-2">
        <h3 className="text-base font-semibold text-white">Live Ingestion &amp; Sync Jobs</h3>
        {jobs.length === 0 ? (
          <p className="text-xs text-slate-400">No live ingestion jobs recorded yet. Live prices unavailable while disconnected.</p>
        ) : (
          <div className="text-xs space-y-1">
            {jobs.map((j) => (
              <div key={j.job_uid} className="flex justify-between border-b border-slate-800/60 py-1">
                <span className="text-slate-300">{j.job_uid} ({j.job_type})</span>
                <span className="text-white font-medium">{j.status}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
