import { Activity, ShieldAlert } from "lucide-react";

export default function MainLayout({ children }) {
  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/70 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-4">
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

          <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/40 bg-amber-500/10 px-3 py-1 text-xs font-medium text-amber-300">
            <ShieldAlert className="h-3.5 w-3.5" />
            Live Trading Disabled (V1)
          </span>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-6 py-8">{children}</main>
    </div>
  );
}
