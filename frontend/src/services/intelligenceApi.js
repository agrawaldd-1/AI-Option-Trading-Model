import { apiClient } from "./api";

export async function fetchVolatilityOverview(params = {}) {
  const res = await apiClient.get("/volatility/overview", { params: { underlying: "NIFTY", configuration_version: "1.0.1", ...params } });
  return res.data;
}

export async function fetchVolatilityHistory(params = {}) {
  const res = await apiClient.get("/volatility/history", { params: { underlying: "NIFTY", configuration_version: "1.0.1", ...params } });
  return res.data;
}

export async function fetchVolatilityRegime(params = {}) {
  const res = await apiClient.get("/volatility/regime", { params: { underlying: "NIFTY", configuration_version: "1.0.1", ...params } });
  return res.data;
}

export async function fetchMarketContextSnapshot(params = {}) {
  const res = await apiClient.get("/market-context/snapshot", { params: { underlying: "NIFTY", configuration_version: "1.0.1", ...params } });
  return res.data;
}

export async function fetchNewsCoverage() {
  const res = await apiClient.get("/news/coverage");
  return res.data;
}

export async function fetchNewsProvidersStatus() {
  const res = await apiClient.get("/news/providers/status");
  return res.data;
}

export async function fetchNewsArticles(params = {}) {
  const res = await apiClient.get("/news/articles", { params });
  return res.data;
}

export async function fetchUpcomingEvents(params = {}) {
  const res = await apiClient.get("/events/upcoming", { params });
  return res.data;
}

export async function fetchEventsRisk(params = {}) {
  const res = await apiClient.get("/events/risk", { params });
  return res.data;
}
