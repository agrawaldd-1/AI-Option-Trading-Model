import { apiClient } from "./api";

export async function fetchStrategyDefinitions() {
  const res = await apiClient.get("/strategies/definitions");
  return res.data;
}

export async function fetchStrategyHistory(params = {}) {
  const res = await apiClient.get("/strategies/history", { params: { underlying: "NIFTY", strategy_version: "1.0.1", ...params } });
  return res.data;
}

export async function fetchStrategySummary(params = {}) {
  const res = await apiClient.get("/strategies/summary", { params: { underlying: "NIFTY", strategy_version: "1.0.1", ...params } });
  return res.data;
}

export async function fetchStrategyQuality() {
  const res = await apiClient.get("/strategies/quality");
  return res.data;
}
