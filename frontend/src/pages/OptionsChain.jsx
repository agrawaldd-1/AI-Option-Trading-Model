import { useEffect, useMemo, useState } from "react";
import { RefreshCw, ShieldAlert } from "lucide-react";
import {
  fetchOptionsAnalysis,
  fetchOptionsChain,
  fetchOptionsCoverage,
  fetchOptionsExpiries,
  fetchOptionsMaxPain,
  selectOptionContract,
} from "../services/optionsApi";

const fmt = (v, digits = 2) => (v === null || v === undefined ? "N/A" : Number(v).toFixed(digits));
const fmtInt = (v) => (v === null || v === undefined ? "N/A" : Number(v).toLocaleString("en-IN"));

export default function OptionsChain() {
  const [coverage, setCoverage] = useState(null);
  const [expiries, setExpiries] = useState([]);
  const [selectedExpiry, setSelectedExpiry] = useState("");
  const [asOfTimestamp, setAsOfTimestamp] = useState("");
  const [chain, setChain] = useState(null);
  const [analysis, setAnalysis] = useState(null);
  const [maxPain, setMaxPain] = useState(null);
  const [loading, setLoading] = useState(true);

  // Contract selection research state
  const [optType, setOptType] = useState("CE");
  const [capital, setCapital] = useState("");
  const [selectionRes, setSelectionRes] = useState(null);
  const [selecting, setSelecting] = useState(false);

  const loadData = async () => {
    setLoading(true);
    try {
      const asOfIso = asOfTimestamp ? new Date(asOfTimestamp).toISOString() : undefined;
      const [covRes, expRes] = await Promise.all([
        fetchOptionsCoverage("NIFTY"),
        fetchOptionsExpiries(asOfIso ? { as_of_timestamp: asOfIso } : {}),
      ]);
      setCoverage(covRes);
      const expItems = expRes.items || [];
      setExpiries(expItems);
      const activeExp = selectedExpiry || expItems[0]?.expiry || "";
      if (!selectedExpiry && activeExp) setSelectedExpiry(activeExp);

      const qParams = {};
      if (activeExp) qParams.expiry = activeExp;
      if (asOfIso) qParams.as_of_timestamp = asOfIso;

      const [chainRes, anaRes, mpRes] = await Promise.all([
        fetchOptionsChain(qParams),
        fetchOptionsAnalysis(qParams),
        fetchOptionsMaxPain(qParams),
      ]);
      setChain(chainRes);
      setAnalysis(anaRes.item);
      setMaxPain(mpRes);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [selectedExpiry, asOfTimestamp]);

  const strikeRows = useMemo(() => {
    const items = chain?.items || [];
    const byStrike = new Map();
    for (const c of items) {
      if (!byStrike.has(c.strike)) byStrike.set(c.strike, { strike: c.strike, CE: null, PE: null });
      byStrike.get(c.strike)[c.option_type] = c;
    }
    return Array.from(byStrike.values()).sort((a, b) => a.strike - b.strike);
  }, [chain]);

  const spot = chain?.snapshot?.spot_price ?? null;
  const atmStrike = useMemo(() => {
    if (spot === null || strikeRows.length === 0) return null;
    return strikeRows.reduce((best, r) => (Math.abs(r.strike - spot) < Math.abs(best - spot) ? r.strike : best), strikeRows[0].strike);
  }, [spot, strikeRows]);

  const runSelection = async () => {
    setSelecting(true);
    try {
      const decTs = asOfTimestamp
        ? new Date(asOfTimestamp).toISOString()
        : chain?.snapshot?.available_at || new Date().toISOString();
      const payload = {
        underlying: "NIFTY",
        requested_option_type: optType,
        decision_timestamp: decTs,
        expiry: selectedExpiry || null,
        operating_mode: "HISTORICAL_EOD_RESEARCH",
        account_capital: capital ? Number(capital) : null,
      };
      const res = await selectOptionContract(payload);
      setSelectionRes(res);
    } finally {
      setSelecting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-3">
            <h2 className="text-2xl font-bold tracking-tight">Options Chain &amp; Contract Selection</h2>
            <span className="rounded-full border border-sky-500/40 bg-sky-500/10 px-2.5 py-0.5 text-xs font-medium text-sky-300">
              NIFTY · HISTORICAL_EOD_RESEARCH
            </span>
          </div>
          <p className="text-sm text-slate-400">
            Reconstructed EOD chains, OI/PCR/Max Pain, theoretical BSM IV &amp; Greeks, and research-only contract screening.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <select
            aria-label="Option Expiry"
            value={selectedExpiry}
            onChange={(e) => setSelectedExpiry(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
          >
            {expiries.length === 0 && <option value="">No Expiries</option>}
            {expiries.map((e) => (
              <option key={e.expiry} value={e.expiry}>
                {e.expiry} ({e.classification})
              </option>
            ))}
          </select>
          <input
            type="datetime-local"
            aria-label="Options As-Of Timestamp"
            value={asOfTimestamp}
            onChange={(e) => setAsOfTimestamp(e.target.value)}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
          />
          <button
            type="button"
            onClick={loadData}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200 hover:bg-slate-700"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Spot (EOD)</div>
          <div className="mt-1 text-lg font-bold">{spot !== null ? fmt(spot) : "Unavailable"}</div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">PCR (OI / Vol)</div>
          <div className="mt-1 text-lg font-bold">
            {fmt(analysis?.pcr_oi, 3)} / {fmt(analysis?.pcr_volume, 3)}
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">Max Pain</div>
          <div className="mt-1 text-lg font-bold text-amber-300">
            {maxPain?.max_pain_strike ? fmt(maxPain.max_pain_strike, 0) : "Unavailable"}
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">ATM IV / Exp Move</div>
          <div className="mt-1 text-lg font-bold text-sky-300">
            {analysis?.atm_iv ? `${(analysis.atm_iv * 100).toFixed(1)}%` : "N/A"} / {fmt(analysis?.expected_move_points, 0)}
          </div>
        </div>
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-3">
          <div className="text-xs text-slate-400">EOD Snapshots</div>
          <div className="mt-1 text-lg font-bold">{fmtInt(coverage?.reconstructed_snapshots)}</div>
        </div>
      </div>

      {/* Research Contract Selection Panel */}
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-100">Research-Only Contract Screening</h3>
            <p className="text-xs text-slate-400">
              Hard-gate eligibility &amp; ranking in HISTORICAL_EOD_RESEARCH mode (live bid/ask &amp; execution disabled).
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Requested Option Type"
              value={optType}
              onChange={(e) => setOptType(e.target.value)}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
            >
              <option value="CE">CE (Call)</option>
              <option value="PE">PE (Put)</option>
            </select>
            <input
              type="number"
              placeholder="Capital (optional)"
              aria-label="Account Capital"
              value={capital}
              onChange={(e) => setCapital(e.target.value)}
              className="w-40 rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-sm text-slate-200"
            />
            <button
              type="button"
              onClick={runSelection}
              disabled={selecting}
              className="rounded-lg bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {selecting ? "Screening..." : "Screen Contracts"}
            </button>
          </div>
        </div>

        {selectionRes && (
          <div className="rounded-lg border border-slate-800 bg-slate-950/60 p-3 text-xs space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-semibold text-slate-200">
                Status: {selectionRes.selection_status} · Execution Authorized: {String(selectionRes.execution_authorized)}
              </span>
              <span className="text-slate-400">Mode: {selectionRes.operating_mode}</span>
            </div>
            {selectionRes.rejection_reasons?.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {selectionRes.rejection_reasons.map((r, i) => (
                  <span key={i} className="inline-flex items-center gap-1 rounded bg-amber-500/10 px-2 py-0.5 text-amber-300">
                    <ShieldAlert className="h-3 w-3" /> {r}
                  </span>
                ))}
              </div>
            )}
            {selectionRes.research_candidates?.length > 0 && (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-800 text-slate-400">
                    <tr>
                      <th className="py-1 pr-3">Strike</th>
                      <th className="py-1 pr-3">Status</th>
                      <th className="py-1 pr-3">Score</th>
                      <th className="py-1 pr-3">Delta</th>
                      <th className="py-1 pr-3">IV</th>
                      <th className="py-1 pr-3">Affordability</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectionRes.research_candidates.slice(0, 5).map((c) => (
                      <tr key={c.instrument_id} className="border-b border-slate-800/50">
                        <td className="py-1 pr-3 font-medium">{c.strike} {c.option_type}</td>
                        <td className="py-1 pr-3 text-sky-300">{c.eligibility_status}</td>
                        <td className="py-1 pr-3">{fmt(c.research_score, 3)}</td>
                        <td className="py-1 pr-3">{fmt(c.supporting_evidence?.delta, 3)}</td>
                        <td className="py-1 pr-3">{c.supporting_evidence?.iv ? `${(c.supporting_evidence.iv * 100).toFixed(1)}%` : "N/A"}</td>
                        <td className="py-1 pr-3">{c.affordability_status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Expiry-wise CE / PE Options Chain Table */}
      <div className="overflow-x-auto rounded-xl border border-slate-800 bg-slate-900">
        <table className="w-full text-right text-xs">
          <thead className="border-b border-slate-800 bg-slate-950/60 text-slate-400">
            <tr>
              <th className="px-2 py-2">CE OI</th>
              <th className="px-2 py-2">CE ChgOI</th>
              <th className="px-2 py-2">CE Vol</th>
              <th className="px-2 py-2">CE IV</th>
              <th className="px-2 py-2">CE Delta</th>
              <th className="px-2 py-2">CE LTP / Settle</th>
              <th className="px-3 py-2 text-center text-slate-200">Strike</th>
              <th className="px-2 py-2">PE LTP / Settle</th>
              <th className="px-2 py-2">PE Delta</th>
              <th className="px-2 py-2">PE IV</th>
              <th className="px-2 py-2">PE Vol</th>
              <th className="px-2 py-2">PE ChgOI</th>
              <th className="px-2 py-2">PE OI</th>
            </tr>
          </thead>
          <tbody>
            {strikeRows.length === 0 && (
              <tr>
                <td colSpan={13} className="px-4 py-6 text-center text-slate-400">
                  No option chain records available for the selected filters.
                </td>
              </tr>
            )}
            {strikeRows.map((row) => {
              const isAtm = atmStrike !== null && row.strike === atmStrike;
              const ce = row.CE;
              const pe = row.PE;
              return (
                <tr key={row.strike} className={`border-b border-slate-800/60 ${isAtm ? "bg-sky-500/10" : "hover:bg-slate-800/40"}`}>
                  <td className="px-2 py-1.5">{fmtInt(ce?.open_interest)}</td>
                  <td className="px-2 py-1.5">{fmtInt(ce?.change_in_open_interest)}</td>
                  <td className="px-2 py-1.5">{fmtInt(ce?.volume)}</td>
                  <td className="px-2 py-1.5">{ce?.implied_volatility ? `${(ce.implied_volatility * 100).toFixed(1)}%` : "N/A"}</td>
                  <td className="px-2 py-1.5">{fmt(ce?.delta, 2)}</td>
                  <td className="px-2 py-1.5">{ce ? `${fmt(ce.last_traded_price)} / ${fmt(ce.settlement_price)}` : "N/A"}</td>
                  <td className="px-3 py-1.5 text-center font-semibold text-slate-100">
                    {row.strike} {isAtm ? "(ATM)" : ""}
                  </td>
                  <td className="px-2 py-1.5">{pe ? `${fmt(pe.last_traded_price)} / ${fmt(pe.settlement_price)}` : "N/A"}</td>
                  <td className="px-2 py-1.5">{fmt(pe?.delta, 2)}</td>
                  <td className="px-2 py-1.5">{pe?.implied_volatility ? `${(pe.implied_volatility * 100).toFixed(1)}%` : "N/A"}</td>
                  <td className="px-2 py-1.5">{fmtInt(pe?.volume)}</td>
                  <td className="px-2 py-1.5">{fmtInt(pe?.change_in_open_interest)}</td>
                  <td className="px-2 py-1.5">{fmtInt(pe?.open_interest)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
