import { apiClient } from "./api";

export async function fetchStructureOverview(symbol = "NSE:NIFTY50-INDEX") {
  const res = await apiClient.get("/structure/overview", { params: { symbol } });
  return res.data;
}

export async function fetchSwings(symbol = "NSE:NIFTY50-INDEX", timeframe = "15m", limit = 100) {
  const res = await apiClient.get("/structure/swings", { params: { symbol, timeframe, limit } });
  return res.data;
}

export async function fetchStructureEvents(symbol = "NSE:NIFTY50-INDEX", timeframe = "15m", limit = 100) {
  const res = await apiClient.get("/structure/events", { params: { symbol, timeframe, limit } });
  return res.data;
}

export async function fetchMarketZones(symbol = "NSE:NIFTY50-INDEX", timeframe = "15m", limit = 100) {
  const res = await apiClient.get("/structure/zones", { params: { symbol, timeframe, limit } });
  return res.data;
}

export async function fetchStructureQuality() {
  const res = await apiClient.get("/structure/quality");
  return res.data;
}
