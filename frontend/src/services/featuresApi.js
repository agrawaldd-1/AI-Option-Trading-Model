import { apiClient } from "./api";

export async function fetchFeatureDefinitions() {
  const res = await apiClient.get("/features/definitions");
  return res.data;
}

export async function fetchFeatureCoverage() {
  const res = await apiClient.get("/features/coverage");
  return res.data;
}

export async function fetchFeatureQuality(limit = 10) {
  const res = await apiClient.get("/features/quality", { params: { limit } });
  return res.data;
}

export async function fetchFeatureJobs(limit = 10) {
  const res = await apiClient.get("/features/jobs", { params: { limit } });
  return res.data;
}
