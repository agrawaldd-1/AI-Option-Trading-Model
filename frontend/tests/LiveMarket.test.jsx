import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import LiveMarket from "../src/pages/LiveMarket";
import * as api from "../src/services/api";

describe("LiveMarket Page", () => {
  it("renders FYERS disconnected status, holdout count, and market-data-only badge", async () => {
    vi.spyOn(api, "fetchBrokerStatus").mockResolvedValue({
      authenticated: false,
      session_status: "DISCONNECTED",
      plan_tier: "STANDARD",
      expired_fo_quota: { remaining_today: 10, daily_limit: 10 },
    });
    vi.spyOn(api, "fetchLiveStatus").mockResolvedValue({
      feed_health: {
        feed_status: "DISCONNECTED",
        delay_seconds: null,
        market_session: { session_state: "CLOSED" },
      },
      holdout_collection: {
        eligible_sessions_available: 0,
        min_required_sessions: 60,
        holdout_status: "INDEPENDENT_HOLDOUT_PENDING",
      },
    });
    vi.spyOn(api, "fetchLiveDataCoverage").mockResolvedValue({
      intraday_executable_option_quotes_count: 0,
    });
    vi.spyOn(api, "fetchLiveIngestionJobs").mockResolvedValue({ items: [] });

    render(<LiveMarket />);

    await waitFor(() => {
      expect(screen.getByText(/FYERS & Live Market Data/i)).toBeInTheDocument();
      expect(screen.getByText(/MARKET_DATA_ONLY \(Orders Disabled\)/i)).toBeInTheDocument();
      expect(screen.getByText(/Live prices unavailable while disconnected/i)).toBeInTheDocument();
    });
  });
});
