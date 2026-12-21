import { apiClient } from "./api";

export async function fetchMLStatus() {
  const res = await apiClient.get("/ml/status");
  return res.data;
}

export async function fetchMLDatasets() {
  const res = await apiClient.get("/ml/datasets");
  return res.data;
}

export async function fetchMLModels() {
  const res = await apiClient.get("/ml/models");
  return res.data;
}

export async function fetchLatestMLPrediction(horizonMinutes = 15) {
  const res = await apiClient.get("/ml/predictions/latest", { params: { horizon_minutes: horizonMinutes } });
  return res.data;
}
