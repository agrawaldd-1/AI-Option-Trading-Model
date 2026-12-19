import { apiClient } from "./api";

export async function fetchSetupHistory(params = {}) {
  const res = await apiClient.get("/setups/history", { params });
  return res.data;
}

export async function fetchSetupStatistics(symbol = "NSE:NIFTY50-INDEX", timeframe = null) {
  const params = { symbol };
  if (timeframe) params.timeframe = timeframe;
  const res = await apiClient.get("/setups/statistics", { params });
  return res.data;
}

export async function fetchSetupQuality() {
  const res = await apiClient.get("/setups/quality");
  return res.data;
}
