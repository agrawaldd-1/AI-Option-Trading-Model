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
