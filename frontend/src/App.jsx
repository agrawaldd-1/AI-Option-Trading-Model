import { BrowserRouter, Route, Routes } from "react-router-dom";
import MainLayout from "./layouts/MainLayout";
import Dashboard from "./pages/Dashboard";
import MarketData from "./pages/MarketData";
import PatternAnalysis from "./pages/PatternAnalysis";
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
        </Routes>
      </MainLayout>
    </BrowserRouter>
  );
}
