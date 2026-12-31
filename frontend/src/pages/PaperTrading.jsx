import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Lock,
  RefreshCw,
  ShieldAlert,
  Unlock,
} from "lucide-react";
import {
  authorizePaperSession,
  clearPaperOperatorToken,
  fetchDecisionContext,
  fetchPaperAccount,
  fetchPaperDailySummary,
  fetchPaperEquityCurve,
  fetchPaperFills,
  fetchPaperOrders,
  fetchPaperPositions,
  fetchPaperReconciliation,
  fetchPaperSessions,
  fetchPaperStatus,
  fetchPaperTrades,
  fetchPaperUnresolvedPositions,
  hasPaperOperatorToken,
  manualExitPaperPosition,
  reconcilePaperLedger,
  revokePaperSession,
  setPaperOperatorToken,
  triggerPaperKillSwitch,
} from "../services/paperApi";

const SESSION_TIMELINE_IST = [
  { time: "08:55", label: "Readiness checks" },
  { time: "09:00", label: "FYERS authentication" },
  { time: "09:05", label: "Historical warmup" },
  { time: "09:10", label: "Pre-market report" },
  { time: "09:15–09:30", label: "Opening observation" },
  { time: "09:30–09:45", label: "Trend confirmation" },
  { time: "09:45–14:45", label: "Eligible entry window" },
  { time: "14:45", label: "Entry cutoff" },
  { time: "15:15", label: "Mandatory square-off attempt" },
  { time: "15:30", label: "Market data collection ends" },
  { time: "15:35", label: "Daily summary" },
  { time: "15:40", label: "Cleanup" },
];

function fmtInr(val) {
  if (val === null || val === undefined || val === "") return "Unavailable";
  const num = Number(val);
  if (!Number.isFinite(num)) return "Unavailable";
  return `₹${num.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`;
}

function fmtSignedInr(val) {
  if (val === null || val === undefined || val === "") return "Unavailable";
  const num = Number(val);
  if (!Number.isFinite(num)) return "Unavailable";
  const prefix = num > 0 ? "+₹" : num < 0 ? "-₹" : "₹";
  return `${prefix}${Math.abs(num).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`;
}

function StatusBadge({ status }) {
  const styles = {
    OPEN: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300",
    PENDING_EXIT: "border-amber-500/40 bg-amber-500/10 text-amber-300",
    UNRESOLVED_EXIT: "border-rose-500/40 bg-rose-500/10 text-rose-300",
    CLOSED: "border-slate-600 bg-slate-800 text-slate-300",
    PASSED: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300",
    FAILED: "border-rose-500/40 bg-rose-500/10 text-rose-300",
    FRESH: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300",
    STALE: "border-amber-500/40 bg-amber-500/10 text-amber-300",
    UNAVAILABLE: "border-rose-500/40 bg-rose-500/10 text-rose-300",
  };
  return (
    <span className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${styles[status] || "border-slate-700 bg-slate-800 text-slate-300"}`}>
      {status || "UNKNOWN"}
    </span>
  );
}

export default function PaperTrading() {
  const [accountUid, setAccountUid] = useState("PAPER_DEFAULT");
  const [tokenInput, setTokenInput] = useState("");
  const [unlocked, setUnlocked] = useState(hasPaperOperatorToken());
  const [activeTab, setActiveTab] = useState("overview");
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [loading, setLoading] = useState(false);
  const [authError, setAuthError] = useState("");
  const [actionMsg, setActionMsg] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  const [statusData, setStatusData] = useState(null);
  const [accountData, setAccountData] = useState(null);
  const [positionsData, setPositionsData] = useState({ items: [], pagination: { total: 0, limit: 50, offset: 0 } });
  const [ordersData, setOrdersData] = useState({ items: [], pagination: { total: 0, limit: 50, offset: 0 } });
  const [fillsData, setFillsData] = useState({ items: [], pagination: { total: 0, limit: 50, offset: 0 } });
  const [tradesData, setTradesData] = useState({ items: [], pagination: { total: 0, limit: 50, offset: 0 } });
  const [sessionsData, setSessionsData] = useState({ items: [] });
  const [dailyData, setDailyData] = useState({ items: [] });
  const [reconData, setReconData] = useState({ items: [] });
  const [equityData, setEquityData] = useState({ points: [], fabricated_points: false });
  const [unresolvedData, setUnresolvedData] = useState({ count: 0, items: [] });
  const [decisionCtx, setDecisionCtx] = useState({ ml: null, strategy: null, risk: null });

  const [posFilter, setPosFilter] = useState("");
  const [opReason, setOpReason] = useState("Operator scheduled action");
  const [sessionDateInput, setSessionDateInput] = useState("");
  const [confirmAction, setConfirmAction] = useState(null);

  const abortRef = useRef(null);
  const backoffRef = useRef(5000);

  const loadAll = useCallback(async () => {
    if (!hasPaperOperatorToken()) return;
    if (abortRef.current) abortRef.current.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setLoading(true);
    setAuthError("");
    try {
      const [st, accRes, posRes, ordRes, fillRes, trdRes, sessRes, dayRes, recRes, eqRes, unresRes, decRes] =
        await Promise.allSettled([
          fetchPaperStatus(accountUid, controller.signal),
          fetchPaperAccount(accountUid, controller.signal),
          fetchPaperPositions({ accountUid, status: posFilter || null }, controller.signal),
          fetchPaperOrders({ accountUid }, controller.signal),
          fetchPaperFills({ accountUid }, controller.signal),
          fetchPaperTrades({ accountUid }, controller.signal),
          fetchPaperSessions(accountUid, controller.signal),
          fetchPaperDailySummary({ accountUid }, controller.signal),
          fetchPaperReconciliation(accountUid, controller.signal),
          fetchPaperEquityCurve(accountUid, controller.signal),
          fetchPaperUnresolvedPositions(accountUid, controller.signal),
          fetchDecisionContext(controller.signal),
        ]);

      if (st.status === "rejected" && (st.reason?.response?.status === 401 || st.reason?.response?.status === 403)) {
        clearPaperOperatorToken();
        setUnlocked(false);
        setAuthError("Unauthorized (401/403). Operator token cleared.");
        return;
      }

      if (st.status === "fulfilled") setStatusData(st.value);
      if (accRes.status === "fulfilled") setAccountData(accRes.value);
      else setAccountData(null);
      if (posRes.status === "fulfilled") setPositionsData(posRes.value);
      if (ordRes.status === "fulfilled") setOrdersData(ordRes.value);
      if (fillRes.status === "fulfilled") setFillsData(fillRes.value);
      if (trdRes.status === "fulfilled") setTradesData(trdRes.value);
      if (sessRes.status === "fulfilled") setSessionsData(sessRes.value);
      if (dayRes.status === "fulfilled") setDailyData(dayRes.value);
      if (recRes.status === "fulfilled") setReconData(recRes.value);
      if (eqRes.status === "fulfilled") setEquityData(eqRes.value);
      if (unresRes.status === "fulfilled") setUnresolvedData(unresRes.value);
      if (decRes.status === "fulfilled") setDecisionCtx(decRes.value);
      backoffRef.current = 5000;
    } catch {
      backoffRef.current = Math.min(30000, backoffRef.current * 2);
    } finally {
      setLoading(false);
    }
  }, [accountUid, posFilter]);

  useEffect(() => {
    const onUnload = () => clearPaperOperatorToken();
    window.addEventListener("beforeunload", onUnload);
    return () => {
      window.removeEventListener("beforeunload", onUnload);
      if (abortRef.current) abortRef.current.abort();
    };
  }, []);

  useEffect(() => {
    if (!unlocked) return undefined;
    loadAll();
    if (!autoRefresh) return undefined;
    const id = setInterval(() => {
      if (document.visibilityState === "visible") {
        loadAll();
      }
    }, backoffRef.current);
    return () => clearInterval(id);
  }, [unlocked, autoRefresh, loadAll]);

  const handleUnlock = (e) => {
    e.preventDefault();
    if (!tokenInput.trim()) return;
    setPaperOperatorToken(tokenInput);
    setTokenInput("");
    setUnlocked(true);
    setAuthError("");
  };

  const handleLock = () => {
    clearPaperOperatorToken();
    setUnlocked(false);
    setStatusData(null);
    setAccountData(null);
  };

  const executeConfirmedAction = async () => {
    if (!confirmAction || submitting) return;
    setSubmitting(true);
    setActionMsg(null);
    const idem = `ui_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;
    try {
      let resp;
      if (confirmAction.type === "authorize") {
        resp = await authorizePaperSession({
          account_uid: accountUid,
          session_date_ist: sessionDateInput || statusData?.trading_date_ist || undefined,
          idempotency_key: idem,
        });
      } else if (confirmAction.type === "revoke") {
        resp = await revokePaperSession({
          account_uid: accountUid,
          session_date_ist: sessionDateInput || statusData?.trading_date_ist || undefined,
          reason: opReason || "Operator revoked session",
          idempotency_key: idem,
        });
      } else if (confirmAction.type === "manual_exit") {
        resp = await manualExitPaperPosition(confirmAction.positionUid, {
          account_uid: accountUid,
          reason: opReason || "OPERATOR_MANUAL_EXIT",
          idempotency_key: idem,
        });
      } else if (confirmAction.type === "reconcile") {
        resp = await reconcilePaperLedger({
          account_uid: accountUid,
          session_date_ist: sessionDateInput || statusData?.trading_date_ist || undefined,
          idempotency_key: idem,
        });
      } else if (confirmAction.type === "halt") {
        resp = await triggerPaperKillSwitch({
          account_uid: accountUid,
          action: "HALT",
          reason: opReason || "Emergency paper halt",
          idempotency_key: idem,
        });
      }
      setActionMsg({ ok: true, text: `Action ${confirmAction.type} completed: ${JSON.stringify(resp)}` });
      setConfirmAction(null);
      await loadAll();
    } catch (err) {
      const detail = err?.response?.data?.detail || err?.message || "Request failed";
      setActionMsg({ ok: false, text: `Action ${confirmAction.type} failed: ${detail}` });
      setConfirmAction(null);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-white">Paper Trading Dashboard</h2>
          <p className="text-sm text-slate-400">
            Simulated paper execution, genuine-quote MTM, and ledger reconciliation (Real broker execution disabled).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            aria-label="Paper Account UID"
            value={accountUid}
            onChange={(e) => setAccountUid(e.target.value)}
            className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-sm text-slate-100"
            placeholder="PAPER_DEFAULT"
          />
          <button
            type="button"
            onClick={() => setAutoRefresh((v) => !v)}
            className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800"
          >
            Auto-Refresh: {autoRefresh ? "ON (5s)" : "OFF"}
          </button>
          <button
            type="button"
            onClick={loadAll}
            disabled={!unlocked || loading}
            className="inline-flex items-center gap-1.5 rounded-md bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-100 hover:bg-slate-700 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Operator In-Memory Unlock Bar */}
      <div className="rounded-lg border border-slate-800 bg-slate-900/70 p-4">
        {!unlocked ? (
          <form onSubmit={handleUnlock} className="flex flex-wrap items-center gap-3">
            <Lock className="h-4 w-4 text-amber-400" />
            <span className="text-sm font-medium text-slate-200">Operator Unlock (In-Memory Only):</span>
            <input
              type="password"
              aria-label="Operator API Key"
              value={tokenInput}
              onChange={(e) => setTokenInput(e.target.value)}
              placeholder="Enter X-Risk-Auth-Token"
              className="min-w-0 basis-full rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-sm text-slate-100 sm:basis-auto sm:flex-1"
            />
            <button
              type="submit"
              className="rounded-md bg-emerald-600 px-4 py-1.5 text-sm font-medium text-white hover:bg-emerald-500"
            >
              Unlock Session
            </button>
            <span className="text-xs text-slate-400">
              Single-operator research credential; never stored in localStorage/sessionStorage/URL. Cleared on reload.
            </span>
          </form>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2 text-sm text-emerald-300">
              <Unlock className="h-4 w-4" />
              <span>Operator session unlocked in memory (single-operator research mode).</span>
            </div>
            <button
              type="button"
              onClick={handleLock}
              className="rounded-md border border-slate-700 bg-slate-800 px-3 py-1 text-xs font-medium text-slate-200 hover:bg-slate-700"
            >
              Lock &amp; Clear Credential
            </button>
          </div>
        )}
        {authError && <p className="mt-2 text-xs text-rose-400">{authError}</p>}
      </div>

      {/* System Health & Safety Banner */}
      {statusData && (
        <div className="grid grid-cols-1 gap-3 rounded-lg border border-slate-800 bg-slate-900/60 p-4 md:grid-cols-4">
          <div>
            <p className="text-xs text-slate-400">Trading Date / Lifecycle</p>
            <p className="text-sm font-semibold text-white">
              {statusData.trading_date_ist} · {statusData.session_lifecycle_state}
            </p>
          </div>
          <div>
            <p className="text-xs text-slate-400">Feed &amp; Checksums</p>
            <p className="text-sm font-semibold text-slate-100">
              Feed: {statusData.market_data_feed_status} · Checksums:{" "}
              {statusData.frozen_checksums_matched ? "MATCHED" : "MISMATCH"}
            </p>
          </div>
          <div>
            <p className="text-xs text-slate-400">Paper Entry Eligibility</p>
            <p className={`text-sm font-semibold ${statusData.entry_eligible ? "text-emerald-300" : "text-amber-300"}`}>
              {statusData.entry_eligible ? "ELIGIBLE" : `BLOCKED (${statusData.entry_blocking_reasons.join(", ")})`}
            </p>
          </div>
          <div>
            <p className="text-xs text-slate-400">Real Execution Safety</p>
            <p className="inline-flex items-center gap-1 text-sm font-semibold text-emerald-300">
              <ShieldAlert className="h-4 w-4 text-amber-400" />
              {!statusData.live_trading_enabled && !statusData.fyers_order_execution_enabled
                ? "DISABLED (PAPER ONLY)"
                : "SAFETY VIOLATION"}
            </p>
          </div>
        </div>
      )}

      {actionMsg && (
        <div
          className={`flex items-center gap-2 rounded-md border p-3 text-xs ${
            actionMsg.ok ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-200" : "border-rose-500/40 bg-rose-500/10 text-rose-200"
          }`}
        >
          {actionMsg.ok ? <CheckCircle2 className="h-4 w-4 shrink-0" /> : <AlertTriangle className="h-4 w-4 shrink-0" />}
          <span className="break-all">{actionMsg.text}</span>
        </div>
      )}

      {/* Navigation Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-2">
        {[
          { id: "overview", label: "Overview & Capital" },
          { id: "positions", label: `Positions (${positionsData.items.length})` },
          { id: "history", label: "Orders, Fills & Trades" },
          { id: "ai", label: "AI Decision Transparency" },
          { id: "controls", label: "Daily Report, Reconciliation & Controls" },
        ].map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setActiveTab(tab.id)}
            className={`rounded-md px-3 py-1.5 text-sm font-medium ${
              activeTab === tab.id ? "bg-emerald-600 text-white" : "bg-slate-900 text-slate-300 hover:bg-slate-800"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Tab 1: Overview & Capital */}
      {activeTab === "overview" && (
        <div className="space-y-6">
          {!accountData ? (
            <div className="rounded-lg border border-slate-800 bg-slate-900/50 p-6 text-sm text-slate-400">
              {unlocked
                ? "Account not found or unavailable for this Account UID."
                : "Unlock operator session above to view paper account capital and performance."}
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
              {[
                ["Initial Capital", fmtInr(accountData.initial_capital)],
                ["Available Cash", fmtInr(accountData.available_cash)],
                ["Reserved Cash", fmtInr(accountData.reserved_cash)],
                ["Open Cost Basis", fmtInr(accountData.open_position_cost_basis)],
                ["Total Equity", fmtInr(accountData.total_equity)],
                ["Gross Realized P&L", fmtSignedInr(accountData.realized_gross_pnl)],
                ["Net Realized P&L", fmtSignedInr(accountData.realized_net_pnl)],
                ["Unrealized P&L", fmtSignedInr(accountData.unrealized_pnl)],
                ["Total Charges", fmtInr(accountData.total_charges)],
                ["Peak Equity", fmtInr(accountData.peak_equity)],
                ["Drawdown", `${(Number(accountData.drawdown_pct || 0) * 100).toFixed(2)}%`],
                ["Valuation Status", accountData.valuation_freshness_status],
                [
                  "Open Positions / Limit",
                  `${accountData.risk_limit_utilization?.open_positions ?? 0} / ${accountData.risk_limit_utilization?.max_open_positions ?? "N/A"}`,
                ],
                [
                  "Trades Today / Limit",
                  `${accountData.risk_limit_utilization?.daily_trades ?? 0} / ${accountData.risk_limit_utilization?.max_trades_per_session ?? "N/A"}`,
                ],
                ["Daily Realized P&L", fmtSignedInr(accountData.risk_limit_utilization?.daily_realized_pnl)],
                ["Weekly Realized P&L", fmtSignedInr(accountData.risk_limit_utilization?.weekly_realized_pnl)],
              ].map(([label, val]) => (
                <div key={label} className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
                  <p className="text-xs text-slate-400">{label}</p>
                  <p className="mt-1 text-base font-semibold text-white">{val}</p>
                </div>
              ))}
            </div>
          )}

          {/* Equity Curve */}
          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
            <h3 className="text-sm font-semibold text-white">Historical Paper Equity Curve (Non-Synthetic)</h3>
            {equityData.points.length === 0 ? (
              <p className="mt-2 text-xs text-slate-400">
                No durable daily equity observations recorded yet. Synthetic equity points are never generated.
              </p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-left text-xs text-slate-300">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      <th className="py-2 pr-4">Date (IST)</th>
                      <th className="py-2 pr-4">Opening Equity</th>
                      <th className="py-2 pr-4">Closing Equity</th>
                      <th className="py-2 pr-4">Realized P&amp;L</th>
                      <th className="py-2">Max Drawdown</th>
                    </tr>
                  </thead>
                  <tbody>
                    {equityData.points.map((pt) => (
                      <tr key={pt.session_date_ist} className="border-b border-slate-800/60">
                        <td className="py-2 pr-4">{pt.session_date_ist}</td>
                        <td className="py-2 pr-4">{fmtInr(pt.opening_equity_inr)}</td>
                        <td className="py-2 pr-4">{fmtInr(pt.closing_equity_inr)}</td>
                        <td className="py-2 pr-4">{fmtSignedInr(pt.realized_pnl_inr)}</td>
                        <td className="py-2">{(Number(pt.max_drawdown_pct || 0) * 100).toFixed(2)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Session Timeline (IST) */}
          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
            <h3 className="text-sm font-semibold text-white">
              Daily Session Timeline (Asia/Kolkata) · Actual State: {statusData?.session_lifecycle_state || "NOT_AUTHORIZED"}
            </h3>
            <div className="mt-3 grid grid-cols-2 gap-2 md:grid-cols-4">
              {SESSION_TIMELINE_IST.map((m) => (
                <div key={m.time} className="rounded border border-slate-800 bg-slate-950/60 p-2.5 text-xs">
                  <span className="font-semibold text-emerald-300">{m.time} IST</span>
                  <p className="mt-0.5 text-slate-300">{m.label}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* Tab 2: Live Positions & Unresolved Exposure */}
      {activeTab === "positions" && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-white">Paper Positions</h3>
            <select
              aria-label="Filter Positions by Status"
              value={posFilter}
              onChange={(e) => setPosFilter(e.target.value)}
              className="rounded-md border border-slate-700 bg-slate-900 px-3 py-1 text-xs text-slate-100"
            >
              <option value="">All Statuses</option>
              <option value="OPEN">OPEN</option>
              <option value="PENDING_EXIT">PENDING_EXIT</option>
              <option value="UNRESOLVED_EXIT">UNRESOLVED_EXIT</option>
              <option value="CLOSED">CLOSED</option>
            </select>
          </div>
          <div className="overflow-x-auto rounded-lg border border-slate-800 bg-slate-900/60">
            <table className="w-full text-left text-xs text-slate-300">
              <thead className="border-b border-slate-800 text-slate-400">
                <tr>
                  <th className="p-3">Contract</th>
                  <th className="p-3">Qty (Lot)</th>
                  <th className="p-3">Entry</th>
                  <th className="p-3">Latest Bid</th>
                  <th className="p-3">SL / Target</th>
                  <th className="p-3">Unrealized P&amp;L</th>
                  <th className="p-3">Quote Freshness</th>
                  <th className="p-3">Status</th>
                  <th className="p-3">Action</th>
                </tr>
              </thead>
              <tbody>
                {positionsData.items.length === 0 ? (
                  <tr>
                    <td colSpan={9} className="p-4 text-center text-slate-400">
                      No paper positions found.
                    </td>
                  </tr>
                ) : (
                  positionsData.items.map((p) => (
                    <tr key={p.position_uid} className="border-b border-slate-800/60">
                      <td className="p-3 font-medium text-white">
                        {p.contract_symbol} ({p.direction})
                      </td>
                      <td className="p-3">
                        {p.open_qty} ({p.lot_size})
                      </td>
                      <td className="p-3">{fmtInr(p.entry_price)}</td>
                      <td className="p-3">{fmtInr(p.current_executable_bid)}</td>
                      <td className="p-3">
                        {fmtInr(p.stop_loss_price)} / {fmtInr(p.target_price)}
                      </td>
                      <td className="p-3">{fmtSignedInr(p.unrealized_pnl_inr)}</td>
                      <td className="p-3">
                        <StatusBadge status={p.quote_freshness_status} />
                      </td>
                      <td className="p-3">
                        <StatusBadge status={p.status} />
                      </td>
                      <td className="p-3">
                        {p.status !== "CLOSED" && (
                          <button
                            type="button"
                            onClick={() => setConfirmAction({ type: "manual_exit", positionUid: p.position_uid })}
                            className="rounded bg-amber-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-amber-500"
                          >
                            Manual Exit
                          </button>
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          {unresolvedData.count > 0 && (
            <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-4 text-xs text-rose-200">
              <p className="font-semibold">Unresolved Market-Close Exposure ({unresolvedData.count})</p>
              {unresolvedData.items.map((u) => (
                <p key={u.position_uid} className="mt-1">
                  {u.position_uid} · {u.contract_symbol} · Qty {u.open_qty} · Last Mark: {fmtInr(u.last_valid_mark_price)} · Reason: {u.reason}
                </p>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Tab 3: Orders, Fills & Trades */}
      {activeTab === "history" && (
        <div className="space-y-6">
          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
            <h3 className="text-sm font-semibold text-white">Simulated Paper Orders ({ordersData.items.length})</h3>
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-left text-xs text-slate-300">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-2 pr-3">Order UID</th>
                    <th className="py-2 pr-3">Contract</th>
                    <th className="py-2 pr-3">Side / Qty</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2">Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {ordersData.items.map((o) => (
                    <tr key={o.order_uid} className="border-b border-slate-800/60">
                      <td className="py-2 pr-3 font-mono">{o.order_uid}</td>
                      <td className="py-2 pr-3">{o.contract_symbol}</td>
                      <td className="py-2 pr-3">
                        {o.side} {o.requested_qty}
                      </td>
                      <td className="py-2 pr-3">{o.status}</td>
                      <td className="py-2">{o.rejection_reason || "SIMULATED_PAPER_ONLY"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
            <h3 className="text-sm font-semibold text-white">Simulated Paper Fills ({fillsData.items.length})</h3>
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-left text-xs text-slate-300">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-2 pr-3">Fill UID</th>
                    <th className="py-2 pr-3">Side / Qty</th>
                    <th className="py-2 pr-3">Fill Price</th>
                    <th className="py-2 pr-3">Slippage</th>
                    <th className="py-2 pr-3">Charges</th>
                    <th className="py-2">Quote UID</th>
                  </tr>
                </thead>
                <tbody>
                  {fillsData.items.map((f) => (
                    <tr key={f.fill_uid} className="border-b border-slate-800/60">
                      <td className="py-2 pr-3 font-mono">{f.fill_uid}</td>
                      <td className="py-2 pr-3">
                        {f.side} {f.fill_qty}
                      </td>
                      <td className="py-2 pr-3">{fmtInr(f.fill_price)}</td>
                      <td className="py-2 pr-3">{fmtInr(f.slippage_inr)}</td>
                      <td className="py-2 pr-3">{fmtInr(f.charges_inr)}</td>
                      <td className="py-2 font-mono">{f.quote_event_uid || "N/A"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
            <h3 className="text-sm font-semibold text-white">Completed Paper Trades ({tradesData.items.length})</h3>
            <div className="mt-2 overflow-x-auto">
              <table className="w-full text-left text-xs text-slate-300">
                <thead className="border-b border-slate-800 text-slate-400">
                  <tr>
                    <th className="py-2 pr-3">Trade UID</th>
                    <th className="py-2 pr-3">Contract</th>
                    <th className="py-2 pr-3">Entry → Exit</th>
                    <th className="py-2 pr-3">Gross P&amp;L</th>
                    <th className="py-2 pr-3">Net P&amp;L</th>
                    <th className="py-2">Exit Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {tradesData.items.map((t) => (
                    <tr key={t.trade_uid} className="border-b border-slate-800/60">
                      <td className="py-2 pr-3 font-mono">{t.trade_uid}</td>
                      <td className="py-2 pr-3">{t.contract_symbol}</td>
                      <td className="py-2 pr-3">
                        {fmtInr(t.entry_price)} → {fmtInr(t.exit_price)}
                      </td>
                      <td className="py-2 pr-3">{fmtSignedInr(t.gross_pnl_inr)}</td>
                      <td className="py-2 pr-3">{fmtSignedInr(t.net_pnl_inr)}</td>
                      <td className="py-2">{t.exit_reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* Tab 4: AI Decision Transparency */}
      {activeTab === "ai" && (
        <div className="space-y-4 rounded-lg border border-slate-800 bg-slate-900/60 p-5">
          <h3 className="text-base font-semibold text-white">Frozen ML Movement Eligibility &amp; Strategy Transparency</h3>
          <div className="rounded border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
            <strong>Model Scope Notice:</strong> The frozen Logistic Regression model (
            <code>{statusData?.frozen_model_uid || "full_99_baseline_control_binary_lr_906a5473"}</code>, policy{" "}
            <code>{statusData?.frozen_policy_version || "11d5.1.0"}</code>) predicts <strong>15-minute movement eligibility</strong>{" "}
            (raw threshold <code>0.35357199572141323</code>). It does NOT predict profitable options trades, directional confidence, or expected return.
          </div>
          <div className="grid grid-cols-1 gap-4 md:grid-cols-3 text-xs">
            <div className="rounded border border-slate-800 bg-slate-950/60 p-3">
              <p className="font-semibold text-slate-200">ML Pipeline Status</p>
              <p className="mt-1 text-slate-400">Status: {decisionCtx.ml?.status || "Unavailable"}</p>
              <p className="text-slate-400">Feature Schema: 99 canonical features</p>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/60 p-3">
              <p className="font-semibold text-slate-200">Strategy Engine Status</p>
              <p className="mt-1 text-slate-400">Status: {decisionCtx.strategy?.status || "Unavailable"}</p>
              <p className="text-slate-400">Profile: SPOT_RESEARCH_BASELINE / ONLINE_LIVE_STRATEGY_V1</p>
            </div>
            <div className="rounded border border-slate-800 bg-slate-950/60 p-3">
              <p className="font-semibold text-slate-200">Risk Engine &amp; Eligibility</p>
              <p className="mt-1 text-slate-400">Kill Switch / Risk: {decisionCtx.risk?.status || "Unavailable"}</p>
              <p className="text-slate-400">Paper Entry Eligible: {statusData ? String(statusData.entry_eligible) : "Unavailable"}</p>
            </div>
          </div>
        </div>
      )}

      {/* Tab 5: Daily Report, Reconciliation & Operator Controls */}
      {activeTab === "controls" && (
        <div className="space-y-6">
          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4 space-y-3">
            <h3 className="text-sm font-semibold text-white">Authenticated Operator Controls (Paper Only)</h3>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <input
                type="date"
                aria-label="Session Date IST"
                value={sessionDateInput}
                onChange={(e) => setSessionDateInput(e.target.value)}
                className="rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
              <input
                type="text"
                aria-label="Operator Reason"
                value={opReason}
                onChange={(e) => setOpReason(e.target.value)}
                placeholder="Reason for state-changing operation"
                className="rounded-md border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-slate-100"
              />
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={!unlocked}
                onClick={() => setConfirmAction({ type: "authorize" })}
                className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                Authorize Paper Session
              </button>
              <button
                type="button"
                disabled={!unlocked}
                onClick={() => setConfirmAction({ type: "revoke" })}
                className="rounded bg-amber-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-50"
              >
                Revoke Session (Block Entries)
              </button>
              <button
                type="button"
                disabled={!unlocked}
                onClick={() => setConfirmAction({ type: "reconcile" })}
                className="rounded bg-sky-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-sky-500 disabled:opacity-50"
              >
                Run Ledger Reconciliation
              </button>
              <button
                type="button"
                disabled={!unlocked}
                onClick={() => setConfirmAction({ type: "halt" })}
                className="rounded bg-rose-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-rose-500 disabled:opacity-50"
              >
                Emergency Entry Halt (Kill Switch)
              </button>
            </div>
          </div>

          {/* Daily Summaries */}
          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
            <h3 className="text-sm font-semibold text-white">Daily Paper Summaries</h3>
            {dailyData.items.length === 0 ? (
              <p className="mt-2 text-xs text-slate-400">No durable daily summaries recorded yet.</p>
            ) : (
              <div className="mt-2 overflow-x-auto">
                <table className="w-full text-left text-xs text-slate-300">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      <th className="py-2 pr-3">Date</th>
                      <th className="py-2 pr-3">Trades</th>
                      <th className="py-2 pr-3">Win Rate</th>
                      <th className="py-2 pr-3">Realized Net P&amp;L</th>
                      <th className="py-2">Charges</th>
                    </tr>
                  </thead>
                  <tbody>
                    {dailyData.items.map((d) => (
                      <tr key={d.session_date_ist} className="border-b border-slate-800/60">
                        <td className="py-2 pr-3">{d.session_date_ist}</td>
                        <td className="py-2 pr-3">{d.trades_count}</td>
                        <td className="py-2 pr-3">{d.win_rate === null ? "Unavailable (0 trades)" : `${(d.win_rate * 100).toFixed(1)}%`}</td>
                        <td className="py-2 pr-3">{fmtSignedInr(d.realized_pnl_inr)}</td>
                        <td className="py-2">{fmtInr(d.total_charges_inr)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Reconciliation History */}
          <div className="rounded-lg border border-slate-800 bg-slate-900/60 p-4">
            <h3 className="text-sm font-semibold text-white">Ledger Reconciliation History</h3>
            {reconData.items.length === 0 ? (
              <p className="mt-2 text-xs text-slate-400">No reconciliation reports yet.</p>
            ) : (
              <div className="mt-2 space-y-2 text-xs">
                {reconData.items.map((r) => (
                  <div key={r.report_uid} className="flex flex-wrap items-center justify-between rounded border border-slate-800 bg-slate-950/60 p-2.5">
                    <span>
                      {r.report_uid} · {r.session_date_ist}
                    </span>
                    <StatusBadge status={r.status} />
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Confirmation Dialog */}
      {confirmAction && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4" role="dialog" aria-modal="true">
          <div className="w-full max-w-md rounded-lg border border-slate-700 bg-slate-900 p-5 space-y-4">
            <h4 className="text-base font-semibold text-white">Confirm Operator Action: {confirmAction.type}</h4>
            <p className="text-xs text-slate-300">
              Account: <strong>{accountUid}</strong> · Reason: <strong>{opReason}</strong>
              {confirmAction.positionUid ? ` · Position: ${confirmAction.positionUid}` : ""}
            </p>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmAction(null)}
                className="rounded border border-slate-700 px-3 py-1.5 text-xs text-slate-300 hover:bg-slate-800"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={executeConfirmedAction}
                className="rounded bg-emerald-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
              >
                {submitting ? "Submitting..." : "Confirm"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
