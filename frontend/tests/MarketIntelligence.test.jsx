import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import MarketIntelligence from "../src/pages/MarketIntelligence";
import * as intelApi from "../src/services/intelligenceApi";

describe("MarketIntelligence Page", () => {
  it("renders volatility overview, regime, and honest unavailable news/event states", async () => {
    vi.spyOn(intelApi, "fetchVolatilityOverview").mockResolvedValue({
      item: {
        vix_value: 14.5,
        vix_trend: "STABLE",
        realized_volatility: 0.12,
        atm_iv: 0.15,
        iv_rv_ratio: 1.25,
        iv_rv_classification: "IV_RELATIVELY_HIGH",
        expected_move_points: 210,
        volatility_regime: "NORMAL_VOLATILITY",
      },
    });
    vi.spyOn(intelApi, "fetchVolatilityRegime").mockResolvedValue({
      item: { supporting_evidence: ["avg_vol_percentile=45.0"], conflicting_evidence: [] },
    });
    vi.spyOn(intelApi, "fetchVolatilityHistory").mockResolvedValue({ items: [] });
    vi.spyOn(intelApi, "fetchMarketContextSnapshot").mockResolvedValue({
      item: {
        volatility_regime: "NORMAL_VOLATILITY",
        news_sentiment: "UNKNOWN",
        event_risk: "UNKNOWN",
        data_quality: "INCOMPLETE",
        unavailable_features: ["news_sentiment", "economic_events"],
      },
    });
    vi.spyOn(intelApi, "fetchNewsCoverage").mockResolvedValue({
      status: "HISTORICAL_NEWS_UNAVAILABLE",
      total_articles: 0,
    });
    vi.spyOn(intelApi, "fetchNewsProvidersStatus").mockResolvedValue({
      providers: [{ provider_name: "external_news_deferred", status: "HISTORICAL_NEWS_UNAVAILABLE" }],
    });
    vi.spyOn(intelApi, "fetchNewsArticles").mockResolvedValue({ items: [] });
    vi.spyOn(intelApi, "fetchUpcomingEvents").mockResolvedValue({ items: [] });
    vi.spyOn(intelApi, "fetchEventsRisk").mockResolvedValue({
      coverage_status: "ECONOMIC_EVENT_COVERAGE_UNKNOWN",
      risk_level: "UNKNOWN",
    });

    render(
      <MemoryRouter>
        <MarketIntelligence />
      </MemoryRouter>
    );

    expect(screen.getByText(/Volatility & Market Intelligence/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("NORMAL_VOLATILITY")).toBeInTheDocument();
      expect(screen.getAllByText(/HISTORICAL_NEWS_UNAVAILABLE/i).length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText(/ECONOMIC_EVENT_COVERAGE_UNKNOWN/i)).toBeInTheDocument();
    });
  });
});
