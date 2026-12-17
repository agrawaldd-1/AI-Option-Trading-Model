import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import App from "../src/App";
import * as api from "../src/services/api";

describe("App", () => {
  it("renders dashboard and displays backend health status", async () => {
    vi.spyOn(api, "fetchHealth").mockResolvedValue({
      status: "ok",
      app_name: "NIFTY Options AI",
      version: "0.1.0",
      environment: "development",
      database: "connected",
      live_trading_enabled: false,
      timestamp: "2026-12-17T00:00:00+00:00",
    });

    render(<App />);

    expect(screen.getByText("NIFTY Options AI")).toBeInTheDocument();
    expect(screen.getByText("Live Trading Disabled (V1)")).toBeInTheDocument();
    expect(screen.getByText("Market Data")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("Connected")).toBeInTheDocument();
      expect(screen.getByText("connected")).toBeInTheDocument();
    });
  });

  it("shows error banner when backend is unreachable", async () => {
    vi.spyOn(api, "fetchHealth").mockRejectedValue(new Error("Network Error"));

    render(<App />);

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Backend unreachable: Network Error"
      );
    });
  });
});
