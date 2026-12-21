import { render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import MachineLearning from "../src/pages/MachineLearning";
import * as mlApi from "../src/services/mlApi";

describe("MachineLearning Page", () => {
  it("renders NOT TRAINED status, dataset manifests, and unavailable probabilities honestly", async () => {
    vi.spyOn(mlApi, "fetchMLStatus").mockResolvedValue({
      ml_pipeline_version: "1.0.0",
      model_status: "NOT_TRAINED",
      datasets_built: 1,
      models_registered: 0,
      execution_authorized: false,
    });
    vi.spyOn(mlApi, "fetchMLDatasets").mockResolvedValue({
      count: 1,
      items: [
        {
          id: 1,
          dataset_uid: "dataset_v1.0.0_15m_spot_abc123",
          research_profile: "SPOT_RESEARCH_BASELINE",
          horizon_name: "15m",
          feature_count: 96,
          accepted_rows: 70000,
          rejected_rows: 19775,
          content_hash: "abc123",
        },
      ],
    });
    vi.spyOn(mlApi, "fetchMLModels").mockResolvedValue({ count: 0, items: [] });
    vi.spyOn(mlApi, "fetchLatestMLPrediction").mockResolvedValue({
      probability_up: null,
      probability_down: null,
      probability_sideways: null,
      forecast_horizon_minutes: 15,
      calibration_status: "NOT_AVAILABLE",
      model_status: "NOT_TRAINED",
      execution_authorized: false,
    });

    render(<MachineLearning />);

    await waitFor(() => {
      expect(screen.getByText("NOT TRAINED · Colab Pending")).toBeInTheDocument();
      expect(screen.getByText(/UNAVAILABLE \(NOT TRAINED\)/i)).toBeInTheDocument();
      expect(screen.getByText("dataset_v1.0.0_15m_spot_abc123")).toBeInTheDocument();
    });
  });
});
