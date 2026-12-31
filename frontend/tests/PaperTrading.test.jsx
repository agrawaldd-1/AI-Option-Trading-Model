import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import PaperTrading from "../src/pages/PaperTrading";
import * as paperApi from "../src/services/paperApi";

vi.mock("../src/services/paperApi", async () => {
  const actual = await vi.importActual("../src/services/paperApi");
  return {
    ...actual,
    fetchPaperStatus: vi.fn(),
    fetchPaperAccount: vi.fn(),
    fetchPaperPositions: vi.fn(),
    fetchPaperOrders: vi.fn(),
    fetchPaperFills: vi.fn(),
    fetchPaperTrades: vi.fn(),
    fetchPaperSessions: vi.fn(),
    fetchPaperDailySummary: vi.fn(),
    fetchPaperReconciliation: vi.fn(),
    fetchPaperEquityCurve: vi.fn(),
    fetchPaperUnresolvedPositions: vi.fn(),
    fetchDecisionContext: vi.fn(),
    authorizePaperSession: vi.fn(),
  };
});

describe("PaperTrading Page", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    paperApi.clearPaperOperatorToken();
    localStorage.clear();
    sessionStorage.clear();

    paperApi.fetchPaperStatus.mockResolvedValue({
      paper_trading_enabled: false,
      paper_session_authorized_flag: false,
      live_trading_enabled: false,
      fyers_order_execution_enabled: false,
      trading_date_ist: "2026-12-31",
      session_lifecycle_state: "NOT_AUTHORIZED",
      session_authorized: false,
      session_expires_at: null,
      market_data_feed_status: "UNAVAILABLE",
      entry_eligible: false,
      entry_blocking_reasons: ["PAPER_TRADING_DISABLED"],
      open_position_count: 1,
      unresolved_exposure_count: 0,
      reconciliation_status: "PASSED",
      frozen_model_uid: "full_99_baseline_control_binary_lr_906a5473",
      frozen_policy_version: "11d5.1.0",
      frozen_checksums_matched: true,
    });
    paperApi.fetchPaperAccount.mockResolvedValue({
      account_uid: "PAPER_DEFAULT",
      risk_account_uid: "SIM_RESEARCH_DEFAULT",
      initial_capital: "500000.0000",
      available_cash: "490851.9707",
      reserved_cash: "0.0000",
      open_position_cost_basis: "9120.3750",
      total_equity: "499972.3457",
      realized_gross_pnl: "0.0000",
      realized_net_pnl: "-27.6543",
      unrealized_pnl: null,
      total_charges: "27.6543",
      peak_equity: "500000.0000",
      drawdown_pct: "0.000055",
      risk_limit_utilization: {
        open_positions: 1,
        max_open_positions: 2,
        daily_trades: 1,
        max_trades_per_session: 4,
        daily_realized_pnl: "0.0000",
        weekly_realized_pnl: "0.0000",
      },
      valuation_timestamp: "2026-12-31T08:00:00Z",
      valuation_freshness_status: "STALE",
      paper_only: true,
      execution_authorized: false,
    });
    paperApi.fetchPaperPositions.mockResolvedValue({
      account_uid: "PAPER_DEFAULT",
      pagination: { total: 1, limit: 50, offset: 0 },
      items: [
        {
          position_uid: "ppos_1",
          contract_symbol: "NSE:NIFTY2710724000CE",
          direction: "BUY_CE",
          status: "PENDING_EXIT",
          open_qty: 75,
          lot_size: 75,
          entry_price: "121.6050",
          current_executable_bid: "120.0000",
          stop_loss_price: "95.0000",
          target_price: "175.0000",
          unrealized_pnl_inr: null,
          realized_pnl_inr: "0.0000",
          holding_duration_seconds: 120,
          quote_freshness_status: "STALE",
          opened_at: "2026-12-31T04:45:00Z",
          closed_at: null,
        },
      ],
    });
    paperApi.fetchPaperOrders.mockResolvedValue({ items: [], pagination: { total: 0, limit: 50, offset: 0 } });
    paperApi.fetchPaperFills.mockResolvedValue({ items: [], pagination: { total: 0, limit: 50, offset: 0 } });
    paperApi.fetchPaperTrades.mockResolvedValue({ items: [], pagination: { total: 0, limit: 50, offset: 0 } });
    paperApi.fetchPaperSessions.mockResolvedValue({ items: [] });
    paperApi.fetchPaperDailySummary.mockResolvedValue({
      items: [
        {
          session_date_ist: "2026-12-31",
          opening_equity_inr: "500000.0000",
          closing_equity_inr: "500000.0000",
          realized_pnl_inr: "0.0000",
          unrealized_pnl_inr: "0.0000",
          total_charges_inr: "0.0000",
          trades_count: 0,
          winning_trades: 0,
          losing_trades: 0,
          win_rate: null,
          max_drawdown_pct: "0.000000",
        },
      ],
    });
    paperApi.fetchPaperReconciliation.mockResolvedValue({
      items: [{ report_uid: "precon_1", session_date_ist: "2026-12-31", status: "PASSED" }],
    });
    paperApi.fetchPaperEquityCurve.mockResolvedValue({ points: [], fabricated_points: false });
    paperApi.fetchPaperUnresolvedPositions.mockResolvedValue({ count: 0, items: [] });
    paperApi.fetchDecisionContext.mockResolvedValue({ ml: { status: "READY" }, strategy: { status: "READY" }, risk: { status: "ACTIVE" } });
  });

  it("unlocks in memory without localStorage, renders capital/positions/AI/daily report, and locks cleanly", async () => {
    render(
      <MemoryRouter>
        <PaperTrading />
      </MemoryRouter>
    );

    expect(screen.getByText(/Operator Unlock \(In-Memory Only\)/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Operator API Key"), { target: { value: "secret_op_key_123" } });
    fireEvent.click(screen.getByRole("button", { name: /Unlock Session/i }));

    // Ensure secret is never persisted in browser storage
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);

    await waitFor(() => expect(screen.getByText(/DISABLED \(PAPER ONLY\)/i)).toBeInTheDocument());
    expect(screen.getAllByText(/₹5,00,000\.00/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("Unavailable")).toBeInTheDocument();

    // Positions tab
    fireEvent.click(screen.getByRole("button", { name: /Positions \(1\)/i }));
    expect(screen.getByText(/NSE:NIFTY2710724000CE/i)).toBeInTheDocument();
    expect(screen.getAllByText("PENDING_EXIT").length).toBeGreaterThanOrEqual(2);

    // AI Decision Transparency tab
    fireEvent.click(screen.getByRole("button", { name: /AI Decision Transparency/i }));
    expect(screen.getByText(/15-minute movement eligibility/i)).toBeInTheDocument();

    // Daily Report & Controls tab
    fireEvent.click(screen.getByRole("button", { name: /Daily Report, Reconciliation & Controls/i }));
    expect(screen.getByText(/Unavailable \(0 trades\)/i)).toBeInTheDocument();
    expect(screen.getByText("PASSED")).toBeInTheDocument();

    // Lock clears token
    fireEvent.click(screen.getByRole("button", { name: /Lock & Clear Credential/i }));
    expect(paperApi.hasPaperOperatorToken()).toBe(false);
  });

  it("clears token on 401 unauthorized response", async () => {
    paperApi.fetchPaperStatus.mockRejectedValueOnce({ response: { status: 401 } });
    render(
      <MemoryRouter>
        <PaperTrading />
      </MemoryRouter>
    );
    fireEvent.change(screen.getByLabelText("Operator API Key"), { target: { value: "bad_key" } });
    fireEvent.click(screen.getByRole("button", { name: /Unlock Session/i }));
    await waitFor(() => expect(screen.getByText(/Unauthorized \(401\/403\)/i)).toBeInTheDocument());
    expect(paperApi.hasPaperOperatorToken()).toBe(false);
  });
});
