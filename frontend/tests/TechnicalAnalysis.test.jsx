import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import TechnicalAnalysis from "../src/pages/TechnicalAnalysis";
import * as featuresApi from "../src/services/featuresApi";
import * as taApi from "../src/services/technicalAnalysisApi";

describe("TechnicalAnalysis Page", () => {
  it("renders historical mode badge and backend indicator values", async () => {
    vi.spyOn(taApi, "fetchTechnicalSnapshot").mockResolvedValue({
      symbol: "NSE:NIFTY50-INDEX",
      timeframe: "5m",
      available: true,
      unavailable_features: ["volume_suite"],
      values: {
        rsi_14: 58.4,
        adx_14: 26.7,
        atr_14: 32.5,
        macd: 12.4,
        ema_ribbon_alignment: "BULLISH",
      },
    });
    vi.spyOn(taApi, "fetchTechnicalSeries").mockResolvedValue({ items: [] });
    vi.spyOn(taApi, "fetchPriceLevels").mockResolvedValue({ levels: {} });
    vi.spyOn(taApi, "fetchMarketStructure").mockResolvedValue({ structure: {} });
    vi.spyOn(taApi, "fetchMarketBreadth").mockResolvedValue({ available: false });
    vi.spyOn(featuresApi, "fetchFeatureCoverage").mockResolvedValue({ total_feature_rows: 100 });
    vi.spyOn(featuresApi, "fetchFeatureJobs").mockResolvedValue({ items: [] });

    render(
      <MemoryRouter>
        <TechnicalAnalysis />
      </MemoryRouter>
    );

    expect(screen.getByText("Historical / Offline Mode")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("58.40")).toBeInTheDocument();
      expect(screen.getByText("BULLISH")).toBeInTheDocument();
      expect(screen.getByText("N/A (Unavailable)")).toBeInTheDocument();
    });
  });
});
