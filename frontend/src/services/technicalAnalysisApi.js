import { apiClient } from "./api";

export async function fetchTechnicalSnapshot(symbol, timeframe, asOfTimestamp = null) {
  const params = { symbol, timeframe };
  if (asOfTimestamp) params.as_of_timestamp = asOfTimestamp;
  const res = await apiClient.get("/technical-analysis/snapshot", { params });
  return res.data;
}

export async function fetchTechnicalSeries(symbol, timeframe, limit = 120, extraParams = {}) {
  const res = await apiClient.get("/technical-analysis/series", {
    params: { symbol, timeframe, limit, ...extraParams },
  });
  return res.data;
}

export async function fetchPriceLevels(symbol, timeframe) {
  const res = await apiClient.get("/technical-analysis/levels", {
    params: { symbol, timeframe },
  });
  return res.data;
}

export async function fetchMarketStructure(symbol, timeframe) {
  const res = await apiClient.get("/technical-analysis/structure", {
    params: { symbol, timeframe },
  });
  return res.data;
}

export async function fetchMarketBreadth(limitDays = 30) {
  const res = await apiClient.get("/technical-analysis/breadth", {
    params: { limit_days: limitDays },
  });
  return res.data;
}
