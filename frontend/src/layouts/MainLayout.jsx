import { Activity, ShieldAlert } from "lucide-react";
import { NavLink } from "react-router-dom";

export default function MainLayout({ children }) {
  const navLinkClass = ({ isActive }) =>
    `rounded-md px-3 py-1.5 text-sm font-medium transition ${
      isActive
        ? "bg-slate-800 text-emerald-300"
        : "text-slate-300 hover:bg-slate-800/60 hover:text-white"
    }`;

  return (
    <div className="min-h-screen overflow-x-hidden bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/70 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
          <div className="flex min-w-0 w-full flex-wrap items-center gap-4">
            <div className="flex items-center gap-3">
              <Activity className="h-6 w-6 text-emerald-400" />
              <div>
                <h1 className="text-lg font-semibold tracking-tight">
                  NIFTY Options AI
                </h1>
                <p className="text-xs text-slate-400">
                  Intraday Options Decision Support &amp; Paper Trading
                </p>
              </div>
            </div>

            <nav className="flex min-w-0 w-full flex-wrap items-center gap-2" aria-label="Primary">
              <NavLink to="/" end className={navLinkClass}>
                System Status
              </NavLink>
              <NavLink to="/market-data" className={navLinkClass}>
                Market Data
              </NavLink>
              <NavLink to="/technical-analysis" className={navLinkClass}>
                Technical Analysis
              </NavLink>
              <NavLink to="/patterns" className={navLinkClass}>
                Pattern Analysis
              </NavLink>
              <NavLink to="/structure" className={navLinkClass}>
                Structure &amp; Setups
              </NavLink>
              <NavLink to="/chart-patterns" className={navLinkClass}>
                Chart Patterns
              </NavLink>
              <NavLink to="/options" className={navLinkClass}>
                Options Chain
              </NavLink>
              <NavLink to="/intelligence" className={navLinkClass}>
                Volatility &amp; News
              </NavLink>
              <NavLink to="/strategies" className={navLinkClass}>
                Strategies
              </NavLink>
              <NavLink to="/ml" className={navLinkClass}>
                ML Pipeline
              </NavLink>
              <NavLink to="/risk-management" className={navLinkClass}>
                Risk Management
              </NavLink>
              <NavLink to="/paper-trading" className={navLinkClass}>
                Paper Trading
              </NavLink>
              <NavLink to="/backtesting" className={navLinkClass}>
                Backtesting
              </NavLink>
              <NavLink to="/live-market" className={navLinkClass}>
                Live Market
              </NavLink>
            </nav>
          </div>

          <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/40 bg-amber-500/10 px-3 py-1 text-xs font-medium text-amber-300">
            <ShieldAlert className="h-3.5 w-3.5" />
            Live Trading Disabled (V1)
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6 sm:py-8">{children}</main>
    </div>
  );
}
