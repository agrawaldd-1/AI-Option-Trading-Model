import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import ChartPatterns from "../src/pages/ChartPatterns";
import * as cpApi from "../src/services/chartPatternsApi";
import * as taApi from "../src/services/technicalAnalysisApi";

describe("ChartPatterns Page", () => {
  it("renders chart patterns, quality status, and volume unavailability", async () => {
    const histSpy = vi.spyOn(cpApi, "fetchChartPatternHistory").mockResolvedValue({
      items: [
        {
          id: 1,
          pattern_type: "DOUBLE_TOP",
          category: "REVERSAL",
          direction_hypothesis: "BEARISH",
          status: "CONFIRMED",
          formation_start: "2025-11-27T04:00:00+00:00",
          formation_end: "2025-11-27T06:00:00+00:00",
          detected_at: "2025-11-27T06:15:00+00:00",
          pattern_version: "1.0.0",
          structure_version: "1.0.1",
          volume_confirmation_status: "UNAVAILABLE",
          reference_boundary: 24100,
          invalidation_level: 24200,
          retest_status: "NONE",
          evidence: ["peaks=(24200.00,24195.00)"],
        },
      ],
    });
    vi.spyOn(cpApi, "fetchChartPatternDetail").mockResolvedValue({
      id: 1,
      pattern_type: "DOUBLE_TOP",
      direction_hypothesis: "BEARISH",
      status: "CONFIRMED",
      formation_start: "2025-11-27T04:00:00+00:00",
      formation_end: "2025-11-27T06:00:00+00:00",
      detected_at: "2025-11-27T06:15:00+00:00",
      pattern_version: "1.0.0",
      structure_version: "1.0.1",
      volume_confirmation_status: "UNAVAILABLE",
      reference_boundary: 24100,
      invalidation_level: 24200,
      retest_status: "NONE",
      evidence: ["peaks=(24200.00,24195.00)"],
      anchors: [],
    });
    const statSpy = vi.spyOn(cpApi, "fetchChartPatternStatistics").mockResolvedValue({
      total_detected: 1,
      by_status: { CONFIRMED: 1 },
    });
    vi.spyOn(cpApi, "fetchChartPatternQuality").mockResolvedValue({
      items: [{ quality_audit_status: "PASSED" }],
    });
    vi.spyOn(taApi, "fetchTechnicalSeries").mockResolvedValue({ items: [] });

    render(
      <MemoryRouter>
        <ChartPatterns />
      </MemoryRouter>
    );

    expect(screen.getByText(/Chart Pattern Analysis/i)).toBeInTheDocument();
    expect(screen.getByLabelText("As-Of Timestamp")).toBeInTheDocument();
    const typeSelect = screen.getByLabelText("Chart Pattern Type");
    expect(typeSelect.querySelectorAll("option").length).toBe(19);
    await waitFor(() => {
      expect(histSpy).toHaveBeenCalledWith(expect.objectContaining({ pattern_version: "1.0.1" }));
      expect(statSpy).toHaveBeenCalledWith("NSE:NIFTY50-INDEX", "15m", null);
      expect(screen.getByText("DOUBLE_TOP")).toBeInTheDocument();
      expect(screen.getByText("PASSED")).toBeInTheDocument();
      expect(screen.getByText(/Volume: UNAVAILABLE/i)).toBeInTheDocument();
    });
  });
});
