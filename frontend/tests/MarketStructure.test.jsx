import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import MarketStructure from "../src/pages/MarketStructure";
import * as setupApi from "../src/services/setupsApi";
import * as structApi from "../src/services/structureApi";
import * as taApi from "../src/services/technicalAnalysisApi";

describe("MarketStructure Page", () => {
  it("renders structure overview, setups, unavailable VWAP reason, and overlay toggles", async () => {
    vi.spyOn(structApi, "fetchStructureOverview").mockResolvedValue({
      timeframes: {
        "1d": { structure_state: "BULLISH", premium_discount_zone: "DISCOUNT" },
        "1h": { structure_state: "BULLISH", premium_discount_zone: "EQUILIBRIUM" },
        "15m": { structure_state: "SIDEWAYS", premium_discount_zone: "PREMIUM" },
        "5m": { structure_state: "UNCERTAIN", premium_discount_zone: "UNAVAILABLE" },
      },
    });
    vi.spyOn(structApi, "fetchSwings").mockResolvedValue({ items: [] });
    vi.spyOn(structApi, "fetchStructureEvents").mockResolvedValue({ items: [] });
    vi.spyOn(structApi, "fetchMarketZones").mockResolvedValue({ items: [] });
    vi.spyOn(setupApi, "fetchSetupHistory").mockResolvedValue({
      items: [
        {
          id: 10,
          setup_name: "VWAP_BOUNCE",
          direction: "NEUTRAL",
          status: "UNAVAILABLE",
          higher_timeframe_context: "BULLISH",
          detected_at: "2025-11-27T04:15:00+00:00",
          setup_version: "1.0.0",
          feature_version: "1.0.1",
          unavailable_reasons: ["genuine_volume_unavailable (bar.volume <= 0)"],
          evidence: ["genuine_volume_unavailable (bar.volume <= 0)"],
        },
      ],
    });
    vi.spyOn(setupApi, "fetchSetupStatistics").mockResolvedValue({ total_detected: 1 });
    vi.spyOn(setupApi, "fetchSetupQuality").mockResolvedValue({
      items: [{ quality_audit_status: "PASSED" }],
    });
    vi.spyOn(taApi, "fetchTechnicalSeries").mockResolvedValue({ items: [] });

    render(
      <MemoryRouter>
        <MarketStructure />
      </MemoryRouter>
    );

    expect(screen.getByText(/Market Structure & Setups/i)).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("VWAP_BOUNCE")).toBeInTheDocument();
      expect(screen.getByText(/Unavailable: genuine_volume_unavailable/i)).toBeInTheDocument();
      expect(screen.getByText(/Quality: PASSED/i)).toBeInTheDocument();
    });

    const fvgCheckbox = screen.getByLabelText("FVG");
    expect(fvgCheckbox).toBeChecked();
    fireEvent.click(fvgCheckbox);
    expect(fvgCheckbox).not.toBeChecked();
  });
});
