import axios from "axios";

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api/v1";

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 5000,
});

export async function fetchHealth() {
  const response = await apiClient.get("/health");
  return response.data;
}

export async function fetchProviderStatus() {
  const response = await apiClient.get("/market-data/providers/status");
  return response.data;
}

export async function testProviderConnection() {
  const response = await apiClient.post("/market-data/providers/test-connection");
  return response.data;
}

export async function fetchCoverage() {
  const response = await apiClient.get("/market-data/coverage");
  return response.data;
}

export async function fetchIngestionJobs(limit = 10) {
  const response = await apiClient.get("/market-data/ingestion/jobs", {
    params: { limit },
  });
  return response.data;
}

export async function fetchQualityReports(limit = 10) {
  const response = await apiClient.get("/market-data/quality", {
    params: { limit },
  });
  return response.data;
}

export async function fetchInstruments(limit = 20) {
  const response = await apiClient.get("/market-data/instruments", {
    params: { limit },
  });
  return response.data;
}

export async function fetchDatasetInventory() {
  const response = await apiClient.get("/market-data/inventory");
  return response.data;
}

export async function runDatasetAudit() {
  const response = await apiClient.post("/market-data/inventory/audit");
  return response.data;
}

export async function fetchQuarantine(limit = 20) {
  const response = await apiClient.get("/market-data/quarantine", {
    params: { limit },
  });
  return response.data;
}

export async function fetchRiskStatus() {
  const response = await apiClient.get("/risk/status");
  return response.data;
}

export async function fetchRiskCapital() {
  const response = await apiClient.get("/risk/capital");
  return response.data;
}

export async function fetchRiskLimits() {
  const response = await apiClient.get("/risk/limits");
  return response.data;
}

export async function fetchRiskExposure() {
  const response = await apiClient.get("/risk/exposure");
  return response.data;
}

export async function fetchRiskKillSwitch() {
  const response = await apiClient.get("/risk/kill-switch");
  return response.data;
}

export async function fetchRiskEvaluations(limit = 20) {
  const response = await apiClient.get("/risk/evaluations", { params: { limit } });
  return response.data;
}

export async function fetchRiskProposals(limit = 20) {
  const response = await apiClient.get("/risk/proposals", { params: { limit } });
  return response.data;
}

export async function fetchRiskStatistics() {
  const response = await apiClient.get("/risk/statistics");
  return response.data;
}

export async function evaluateSyntheticRisk(payload, authToken) {
  const response = await apiClient.post("/risk/evaluate", payload, {
    headers: authToken ? { "X-Risk-Auth-Token": authToken } : {},
  });
  return response.data;
}

export async function haltKillSwitch(payload, authToken) {
  const response = await apiClient.post("/risk/kill-switch/halt", payload, {
    headers: authToken ? { "X-Risk-Auth-Token": authToken } : {},
  });
  return response.data;
}

export async function resetKillSwitch(payload, authToken) {
  const response = await apiClient.post("/risk/kill-switch/reset", payload, {
    headers: authToken ? { "X-Risk-Auth-Token": authToken } : {},
  });
  return response.data;
}

export async function fetchBacktestStatus() {
  const response = await apiClient.get("/backtesting/status");
  return response.data;
}

export async function fetchBacktestReadiness() {
  const response = await apiClient.get("/backtesting/data-readiness");
  return response.data;
}

export async function fetchBacktestRuns(limit = 20) {
  const response = await apiClient.get("/backtesting/runs", { params: { limit } });
  return response.data;
}

export async function fetchBacktestPerformance(runId) {
  const response = await apiClient.get(`/backtesting/runs/${runId}/performance`);
  return response.data;
}

export async function fetchBrokerStatus() {
  const response = await apiClient.get("/broker/status");
  return response.data;
}

export async function fetchLiveStatus() {
  const response = await apiClient.get("/live/status");
  return response.data;
}

export async function fetchLiveDataCoverage() {
  const response = await apiClient.get("/live/data-coverage");
  return response.data;
}

export async function fetchLiveIngestionJobs(limit = 10) {
  const response = await apiClient.get("/live/ingestion-jobs", { params: { limit } });
  return response.data;
}

export async function fetchFyersLoginUrl(authToken) {
  const response = await apiClient.get("/broker/auth/login-url", {
    headers: authToken ? { "X-Risk-Auth-Token": authToken } : {},
  });
  return response.data;
}

export async function disconnectFyersBroker(authToken) {
  const response = await apiClient.post(
    "/broker/disconnect",
    {},
    { headers: authToken ? { "X-Risk-Auth-Token": authToken } : {} }
  );
  return response.data;
}
