import { apiClient } from "./api";

// Strictly in-memory credential (never persisted to localStorage, sessionStorage, IndexedDB, URL, or VITE_*)
let _inMemoryOperatorToken = "";

export function setPaperOperatorToken(token) {
  _inMemoryOperatorToken = typeof token === "string" ? token.trim() : "";
}

export function clearPaperOperatorToken() {
  _inMemoryOperatorToken = "";
}

export function hasPaperOperatorToken() {
  return _inMemoryOperatorToken.length > 0;
}

function _authHeaders() {
  if (!_inMemoryOperatorToken) {
    return {};
  }
  return { "X-Risk-Auth-Token": _inMemoryOperatorToken };
}

export async function fetchPaperStatus(accountUid = "PAPER_DEFAULT", signal) {
  const res = await apiClient.get("/paper/status", {
    params: { account_uid: accountUid },
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function fetchPaperAccount(accountUid = "PAPER_DEFAULT", signal) {
  const res = await apiClient.get("/paper/account", {
    params: { account_uid: accountUid },
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function fetchPaperPositions(
  { accountUid = "PAPER_DEFAULT", status = null, limit = 50, offset = 0 } = {},
  signal
) {
  const params = { account_uid: accountUid, limit, offset };
  if (status) params.status = status;
  const res = await apiClient.get("/paper/positions", {
    params,
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function fetchPaperOrders(
  { accountUid = "PAPER_DEFAULT", status = null, sessionDateIst = null, limit = 50, offset = 0 } = {},
  signal
) {
  const params = { account_uid: accountUid, limit, offset };
  if (status) params.status = status;
  if (sessionDateIst) params.session_date_ist = sessionDateIst;
  const res = await apiClient.get("/paper/orders", {
    params,
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function fetchPaperFills(
  { accountUid = "PAPER_DEFAULT", sessionDateIst = null, limit = 50, offset = 0 } = {},
  signal
) {
  const params = { account_uid: accountUid, limit, offset };
  if (sessionDateIst) params.session_date_ist = sessionDateIst;
  const res = await apiClient.get("/paper/fills", {
    params,
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function fetchPaperTrades(
  { accountUid = "PAPER_DEFAULT", sessionDateIst = null, exitReason = null, limit = 50, offset = 0 } = {},
  signal
) {
  const params = { account_uid: accountUid, limit, offset };
  if (sessionDateIst) params.session_date_ist = sessionDateIst;
  if (exitReason) params.exit_reason = exitReason;
  const res = await apiClient.get("/paper/trades", {
    params,
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function fetchPaperSessions(accountUid = "PAPER_DEFAULT", signal) {
  const res = await apiClient.get("/paper/sessions", {
    params: { account_uid: accountUid },
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function fetchPaperDailySummary(
  { accountUid = "PAPER_DEFAULT", sessionDateIst = null } = {},
  signal
) {
  const params = { account_uid: accountUid };
  if (sessionDateIst) params.session_date_ist = sessionDateIst;
  const res = await apiClient.get("/paper/daily-summary", {
    params,
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function fetchPaperReconciliation(accountUid = "PAPER_DEFAULT", signal) {
  const res = await apiClient.get("/paper/reconciliation", {
    params: { account_uid: accountUid },
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function fetchPaperEquityCurve(accountUid = "PAPER_DEFAULT", signal) {
  const res = await apiClient.get("/paper/equity-curve", {
    params: { account_uid: accountUid },
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function fetchPaperUnresolvedPositions(accountUid = "PAPER_DEFAULT", signal) {
  const res = await apiClient.get("/paper/unresolved-positions", {
    params: { account_uid: accountUid },
    headers: _authHeaders(),
    signal,
  });
  return res.data;
}

export async function authorizePaperSession(payload) {
  const res = await apiClient.post("/paper/session/authorize", payload, {
    headers: _authHeaders(),
  });
  return res.data;
}

export async function revokePaperSession(payload) {
  const res = await apiClient.post("/paper/session/revoke", payload, {
    headers: _authHeaders(),
  });
  return res.data;
}

export async function manualExitPaperPosition(positionId, payload) {
  const res = await apiClient.post(`/paper/positions/${encodeURIComponent(positionId)}/exit`, payload, {
    headers: _authHeaders(),
  });
  return res.data;
}

export async function reconcilePaperLedger(payload) {
  const res = await apiClient.post("/paper/reconcile", payload, {
    headers: _authHeaders(),
  });
  return res.data;
}

export async function triggerPaperKillSwitch(payload) {
  const res = await apiClient.post("/paper/kill-switch", payload, {
    headers: _authHeaders(),
  });
  return res.data;
}

export async function fetchDecisionContext(signal) {
  const [mlRes, stratRes, riskRes] = await Promise.allSettled([
    apiClient.get("/ml/status", { signal }),
    apiClient.get("/strategies/status", { signal }),
    apiClient.get("/risk/status", { signal }),
  ]);
  return {
    ml: mlRes.status === "fulfilled" ? mlRes.value.data : null,
    strategy: stratRes.status === "fulfilled" ? stratRes.value.data : null,
    risk: riskRes.status === "fulfilled" ? riskRes.value.data : null,
  };
}
