import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import RiskManagement from "../src/pages/RiskManagement";
import * as api from "../src/services/api";

describe("RiskManagement Page", () => {
  it("renders capital overview, kill-switch state, and synthetic-vs-historical notices", async () => {
    vi.spyOn(api, "fetchRiskStatus").mockResolvedValue({
      config_version: "1.0.0",
      kill_switch_state: "ACTIVE",
      research_only: true,
      execution_authorized: false,
    });
    vi.spyOn(api, "fetchRiskCapital").mockResolvedValue({
      budget: {
        total_equity: 500000,
        available_cash: 500000,
        effective_risk_budget_inr: 5000,
        per_trade_risk_budget_inr: 5000,
      },
    });
    vi.spyOn(api, "fetchRiskLimits").mockResolvedValue({
      daily_loss_utilization_pct: 0.0,
      current_drawdown_pct: 0.0,
    });
    vi.spyOn(api, "fetchRiskExposure").mockResolvedValue({
      open_positions_count: 0,
      max_open_positions: 2,
      used_capital: 0,
    });
    vi.spyOn(api, "fetchRiskKillSwitch").mockResolvedValue({
      state: "ACTIVE",
      reason: "Initialized simulated research account",
    });
    vi.spyOn(api, "fetchRiskEvaluations").mockResolvedValue({ items: [] });
    vi.spyOn(api, "fetchRiskProposals").mockResolvedValue({ items: [] });
    vi.spyOn(api, "fetchRiskStatistics").mockResolvedValue({
      total_evaluations: 10,
      approved_count: 0,
      rejected_count: 10,
    });

    render(<RiskManagement />);

    await waitFor(() => {
      expect(screen.getByText(/Risk Management & Capital Protection/i)).toBeInTheDocument();
      expect(screen.getByText(/RESEARCH_ONLY \(Execution Disabled\)/i)).toBeInTheDocument();
      expect(screen.getByText(/SYNTHETIC_FIXTURE/i)).toBeInTheDocument();
      expect(screen.getByText(/Historical intraday option quotes/i)).toBeInTheDocument();
    });
  });
});
