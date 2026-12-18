import { apiClient } from "./api";

export async function fetchPatternHistory(params = {}) {
  const res = await apiClient.get("/patterns/history", { params });
  return res.data;
}

export async function fetchPatternStatistics(symbol = "NSE:NIFTY50-INDEX", timeframe = null) {
  const params = { symbol };
  if (timeframe) params.timeframe = timeframe;
  const res = await apiClient.get("/patterns/statistics", { params });
  return res.data;
}

export async function fetchPatternQuality() {
  const res = await apiClient.get("/patterns/quality");
  return res.data;
}
