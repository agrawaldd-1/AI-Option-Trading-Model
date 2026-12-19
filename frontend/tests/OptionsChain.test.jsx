import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import OptionsChain from "../src/pages/OptionsChain";
import * as optApi from "../src/services/optionsApi";

describe("OptionsChain Page", () => {
  it("renders historical EOD mode, missing-data N/A states, and contract rejection reasons", async () => {
    vi.spyOn(optApi, "fetchOptionsCoverage").mockResolvedValue({
      reconstructed_snapshots: 500,
    });
    vi.spyOn(optApi, "fetchOptionsExpiries").mockResolvedValue({
      items: [{ expiry: "2025-11-27", classification: "MONTHLY" }],
    });
    vi.spyOn(optApi, "fetchOptionsChain").mockResolvedValue({
      snapshot: { spot_price: null, available_at: "2025-11-20T12:30:00+00:00" },
      items: [
        {
          instrument_id: 1,
          strike: 24000,
          option_type: "CE",
          last_traded_price: null,
          settlement_price: 120.5,
          volume: 0,
          open_interest: 100000,
          change_in_open_interest: null,
          implied_volatility: null,
          delta: null,
        },
      ],
    });
    vi.spyOn(optApi, "fetchOptionsAnalysis").mockResolvedValue({
      item: { pcr_oi: 1.15, pcr_volume: null, atm_iv: null, expected_move_points: null },
    });
    vi.spyOn(optApi, "fetchOptionsMaxPain").mockResolvedValue({
      max_pain_strike: 24000,
    });
    vi.spyOn(optApi, "selectOptionContract").mockResolvedValue({
      selection_status: "NO_ELIGIBLE_CONTRACT",
      operating_mode: "HISTORICAL_EOD_RESEARCH",
      execution_authorized: false,
      rejection_reasons: ["CONTEMPORANEOUS_INTRADAY_QUOTE_UNAVAILABLE"],
      research_candidates: [],
    });

    render(
      <MemoryRouter>
        <OptionsChain />
      </MemoryRouter>
    );

    expect(screen.getByText(/NIFTY · HISTORICAL_EOD_RESEARCH/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("Unavailable")).toBeInTheDocument();
      expect(screen.getAllByText("24000").length).toBeGreaterThanOrEqual(1);
    });

    fireEvent.click(screen.getByRole("button", { name: /Screen Contracts/i }));
    await waitFor(() => {
      expect(screen.getByText(/NO_ELIGIBLE_CONTRACT/i)).toBeInTheDocument();
      expect(screen.getByText(/CONTEMPORANEOUS_INTRADAY_QUOTE_UNAVAILABLE/i)).toBeInTheDocument();
    });
  });
});
