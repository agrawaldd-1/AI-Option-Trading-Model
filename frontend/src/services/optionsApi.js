import { apiClient } from "./api";

export async function fetchOptionsCoverage(underlying = "NIFTY") {
  const res = await apiClient.get("/options/coverage", { params: { underlying } });
  return res.data;
}

export async function fetchOptionsExpiries(params = {}) {
  const res = await apiClient.get("/options/expiries", { params: { underlying: "NIFTY", ...params } });
  return res.data;
}

export async function fetchOptionsChain(params = {}) {
  const res = await apiClient.get("/options/chain", { params: { underlying: "NIFTY", ...params } });
  return res.data;
}

export async function fetchOptionsAnalysis(params = {}) {
  const res = await apiClient.get("/options/analysis", { params: { underlying: "NIFTY", ...params } });
  return res.data;
}

export async function fetchOptionsPcr(params = {}) {
  const res = await apiClient.get("/options/pcr", { params: { underlying: "NIFTY", ...params } });
  return res.data;
}

export async function fetchOptionsMaxPain(params = {}) {
  const res = await apiClient.get("/options/max-pain", { params: { underlying: "NIFTY", ...params } });
  return res.data;
}

export async function fetchOptionsIvSurface(params = {}) {
  const res = await apiClient.get("/options/iv-surface", { params: { underlying: "NIFTY", ...params } });
  return res.data;
}

export async function fetchOptionsQuality() {
  const res = await apiClient.get("/options/quality");
  return res.data;
}

export async function selectOptionContract(payload) {
  const res = await apiClient.post("/options/select-contract", payload);
  return res.data;
}
