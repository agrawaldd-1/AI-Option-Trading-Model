import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import Backtesting from "../src/pages/Backtesting";
import * as api from "../src/services/api";

describe("Backtesting Page", () => {
  it("renders INSUFFICIENT_EXECUTION_DATA notice and omitted metrics when intraday options data is unavailable", async () => {
    vi.spyOn(api, "fetchBacktestStatus").mockResolvedValue({
      config_version: "1.0.0",
      historical_backtest_status: "INSUFFICIENT_EXECUTION_DATA",
      options_profitability_claimed: false,
    });
    vi.spyOn(api, "fetchBacktestReadiness").mockResolvedValue({
      intraday_executable_option_quotes_count: 0,
      eod_options_contracts_count: 1230237,
    });
    vi.spyOn(api, "fetchBacktestRuns").mockResolvedValue({ items: [] });

    render(<Backtesting />);

    await waitFor(() => {
      expect(screen.getByText(/Backtesting & Performance Analytics/i)).toBeInTheDocument();
      expect(screen.getByText(/INSUFFICIENT_EXECUTION_DATA/i)).toBeInTheDocument();
      expect(screen.getByText(/Equity curve unavailable/i)).toBeInTheDocument();
    });
  });
});
