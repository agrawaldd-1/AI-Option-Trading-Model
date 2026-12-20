import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import StrategyEngine from "../src/pages/StrategyEngine";
import * as stratApi from "../src/services/strategiesApi";

describe("StrategyEngine Page", () => {
  it("renders research-only strategy signals, quality status, and execution-disabled badge", async () => {
    vi.spyOn(stratApi, "fetchStrategyDefinitions").mockResolvedValue({
      items: [{ strategy_name: "OPENING_RANGE_BREAKOUT" }],
    });
    vi.spyOn(stratApi, "fetchStrategyHistory").mockResolvedValue({
      items: [
        {
          signal_uid: "sig1",
          strategy_name: "OPENING_RANGE_BREAKOUT",
          decision: "BUY_CE",
          lifecycle_status: "ACTIVE",
          available_at: "2025-11-20T04:15:00+00:00",
          daily_trend: "BULLISH",
          htf_bias: "BULLISH",
          volatility_regime: "NORMAL_VOLATILITY",
          supporting_evidence: ["setup=OPENING_RANGE_BREAKOUT(BULLISH)", "5m_bullish_close"],
          rejection_reasons: [],
          execution_authorized: false,
        },
      ],
    });
    vi.spyOn(stratApi, "fetchStrategySummary").mockResolvedValue({
      total_signals: 1,
      by_decision: { BUY_CE: 1 },
    });
    vi.spyOn(stratApi, "fetchStrategyQuality").mockResolvedValue({
      items: [{ quality_audit_status: "PASSED" }],
    });

    render(
      <MemoryRouter>
        <StrategyEngine />
      </MemoryRouter>
    );

    expect(screen.getByText(/Research Decisions Only · Execution Disabled/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getAllByText("OPENING_RANGE_BREAKOUT").length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText("PASSED")).toBeInTheDocument();
    });
  });
});
