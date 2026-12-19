import { apiClient } from "./api";

export async function fetchChartPatternHistory(params = {}) {
  const res = await apiClient.get("/chart-patterns/history", { params });
  return res.data;
}

export async function fetchChartPatternDetail(patternId, asOfTimestamp = null) {
  const params = {};
  if (asOfTimestamp) params.as_of_timestamp = asOfTimestamp;
  const res = await apiClient.get(`/chart-patterns/${patternId}`, { params });
  return res.data;
}

export async function fetchChartPatternStatistics(symbol = "NSE:NIFTY50-INDEX", timeframe = null) {
  const params = { symbol };
  if (timeframe) params.timeframe = timeframe;
  const res = await apiClient.get("/chart-patterns/statistics", { params });
  return res.data;
}

export async function fetchChartPatternQuality() {
  const res = await apiClient.get("/chart-patterns/quality");
  return res.data;
}
