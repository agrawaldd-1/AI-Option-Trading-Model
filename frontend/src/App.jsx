import { BrowserRouter, Route, Routes } from "react-router-dom";
import MainLayout from "./layouts/MainLayout";
import Backtesting from "./pages/Backtesting";
import ChartPatterns from "./pages/ChartPatterns";
import Dashboard from "./pages/Dashboard";
import LiveMarket from "./pages/LiveMarket";
import MachineLearning from "./pages/MachineLearning";
import MarketData from "./pages/MarketData";
import MarketIntelligence from "./pages/MarketIntelligence";
import MarketStructure from "./pages/MarketStructure";
import OptionsChain from "./pages/OptionsChain";
import PaperTrading from "./pages/PaperTrading";
import PatternAnalysis from "./pages/PatternAnalysis";
import RiskManagement from "./pages/RiskManagement";
import StrategyEngine from "./pages/StrategyEngine";
import TechnicalAnalysis from "./pages/TechnicalAnalysis";

export default function App() {
  return (
    <BrowserRouter>
      <MainLayout>
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/market-data" element={<MarketData />} />
          <Route path="/technical-analysis" element={<TechnicalAnalysis />} />
          <Route path="/patterns" element={<PatternAnalysis />} />
          <Route path="/structure" element={<MarketStructure />} />
          <Route path="/chart-patterns" element={<ChartPatterns />} />
          <Route path="/options" element={<OptionsChain />} />
          <Route path="/intelligence" element={<MarketIntelligence />} />
          <Route path="/strategies" element={<StrategyEngine />} />
          <Route path="/ml" element={<MachineLearning />} />
          <Route path="/risk-management" element={<RiskManagement />} />
          <Route path="/paper-trading" element={<PaperTrading />} />
          <Route path="/backtesting" element={<Backtesting />} />
          <Route path="/live-market" element={<LiveMarket />} />
        </Routes>
      </MainLayout>
    </BrowserRouter>
  );
}
