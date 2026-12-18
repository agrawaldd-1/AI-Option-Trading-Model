import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import PatternAnalysis from "../src/pages/PatternAnalysis";
import * as patApi from "../src/services/patternsApi";
import * as taApi from "../src/services/technicalAnalysisApi";

describe("PatternAnalysis Page", () => {
  it("renders historical mode and displays pattern detections", async () => {
    vi.spyOn(patApi, "fetchPatternHistory").mockResolvedValue({
      items: [
        {
          id: 1,
          pattern_name: "HAMMER",
          timeframe: "5m",
          direction: "BULLISH",
          confirmation_status: "CONFIRMED",
          context_status: "SUPPORTIVE",
          detected_at: "2025-11-27T04:15:00+00:00",
          confirmation_level: 24100,
          invalidation_level: 24050,
          pattern_version: "1.0.0",
          feature_version: "1.0.1",
          evidence: ["lower_wick/body=2.50 >= 2.0"],
        },
      ],
    });
    vi.spyOn(patApi, "fetchPatternStatistics").mockResolvedValue({
      total_detected: 1,
      by_status: { CONFIRMED: 1 },
    });
    vi.spyOn(patApi, "fetchPatternQuality").mockResolvedValue({
      items: [{ quality_audit_status: "PASSED" }],
    });
    vi.spyOn(taApi, "fetchTechnicalSeries").mockResolvedValue({ items: [] });

    render(
      <MemoryRouter>
        <PatternAnalysis />
      </MemoryRouter>
    );

    expect(screen.getByText("Pattern Analysis")).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText("HAMMER")).toBeInTheDocument();
      expect(screen.getByText("PASSED")).toBeInTheDocument();
    });
  });
});
