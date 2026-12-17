import axios from "axios";

const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000/api/v1";

export const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 5000,
});

export async function fetchHealth() {
  const response = await apiClient.get("/health");
  return response.data;
}

export async function fetchProviderStatus() {
  const response = await apiClient.get("/market-data/providers/status");
  return response.data;
}

export async function testProviderConnection() {
  const response = await apiClient.post("/market-data/providers/test-connection");
  return response.data;
}

export async function fetchCoverage() {
  const response = await apiClient.get("/market-data/coverage");
  return response.data;
}

export async function fetchIngestionJobs(limit = 10) {
  const response = await apiClient.get("/market-data/ingestion/jobs", {
    params: { limit },
  });
  return response.data;
}

export async function fetchQualityReports(limit = 10) {
  const response = await apiClient.get("/market-data/quality", {
    params: { limit },
  });
  return response.data;
}

export async function fetchInstruments(limit = 20) {
  const response = await apiClient.get("/market-data/instruments", {
    params: { limit },
  });
  return response.data;
}

export async function fetchDatasetInventory() {
  const response = await apiClient.get("/market-data/inventory");
  return response.data;
}

export async function runDatasetAudit() {
  const response = await apiClient.post("/market-data/inventory/audit");
  return response.data;
}

export async function fetchQuarantine(limit = 20) {
  const response = await apiClient.get("/market-data/quarantine", {
    params: { limit },
  });
  return response.data;
}
