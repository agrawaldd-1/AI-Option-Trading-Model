"""SQLAlchemy ORM models package."""

from app.models.chart_patterns import (
    ChartPatternAnchor,
    ChartPatternBoundary,
    ChartPatternDefinitionModel,
    ChartPatternDetectionJob,
    ChartPatternLifecycleEvent,
    ChartPatternQualityReport,
    DetectedChartPattern,
)
from app.models.data_quality_report import DataQualityReport
from app.models.features import (
    FeatureCheckpoint,
    FeatureComputationJob,
    FeatureDefinition,
    FeatureQualityReport,
    FeatureSet,
    MarketFeature,
)
from app.models.ingestion_job import IngestionJob
from app.models.instrument import Instrument
from app.models.market_candle import MarketCandle
from app.models.market_structure import (
    MarketStructureEvent,
    MarketZone,
    MarketZoneEvent,
    StructureDetectionJob,
    StructureQualityReport,
    StructureStateSnapshot,
    SwingPoint,
)
from app.models.ml import (
    MLComputationJob,
    MLDatasetQualityReport,
    MLDatasetSplit,
    MLDatasetVersion,
    MLDriftReport,
    MLExperiment,
    MLFeatureDefinition,
    MLModelEvaluation,
    MLWalkForwardResult,
    ModelPrediction,
    ModelVersion,
)
from app.models.options_analysis import (
    ContractSelectionCandidate,
    ContractSelectionRun,
    InstrumentMasterHistory,
    OptionChainAnalysis,
    OptionChainSnapshot,
    OptionContractDerivedMetric,
    OptionQuote,
    OptionsComputationJob,
    OptionsQualityReport,
)
from app.models.paper_trading import (
    PaperAccount,
    PaperDailySummary,
    PaperFill,
    PaperOrder,
    PaperPosition,
    PaperPositionEvent,
    PaperTrade,
)
from app.models.patterns import (
    DetectedPattern,
    PatternDefinitionModel,
    PatternDetectionJob,
    PatternLifecycleEvent,
    PatternQualityReport,
)
from app.models.phase9_intelligence import (
    EconomicEvent,
    EconomicEventVersion,
    EventRiskSnapshot,
    MarketContextSnapshot,
    NewsArticle,
    NewsArticleVersion,
    NewsClassification,
    NewsProviderIngestionJob,
    NewsSentimentSnapshot,
    VolatilityComputationJob,
    VolatilityQualityReport,
    VolatilityRegimeEvent,
    VolatilitySnapshot,
)
from app.models.phase3_data import (
    DatasetInventory,
    IngestionCheckpoint,
    QuarantinedRecord,
)
from app.models.raw_market_data import RawMarketData
from app.models.setups import (
    DetectedSetup,
    SetupDefinitionModel,
    SetupDetectionJob,
    SetupLifecycleEvent,
)
from app.models.strategies import (
    StrategyComputationJob,
    StrategyDecisionLedger,
    StrategyDefinitionModel,
    StrategyQualityReport,
    StrategySignal,
    StrategySignalLifecycleEvent,
)

__all__ = [
    "Instrument",
    "MarketCandle",
    "RawMarketData",
    "IngestionJob",
    "DataQualityReport",
    "DatasetInventory",
    "IngestionCheckpoint",
    "QuarantinedRecord",
    "FeatureDefinition",
    "FeatureSet",
    "MarketFeature",
    "FeatureComputationJob",
    "FeatureCheckpoint",
    "FeatureQualityReport",
    "PatternDefinitionModel",
    "DetectedPattern",
    "PatternLifecycleEvent",
    "PatternDetectionJob",
    "PatternQualityReport",
    "SwingPoint",
    "MarketStructureEvent",
    "MarketZone",
    "MarketZoneEvent",
    "StructureStateSnapshot",
    "StructureDetectionJob",
    "StructureQualityReport",
    "SetupDefinitionModel",
    "DetectedSetup",
    "SetupLifecycleEvent",
    "SetupDetectionJob",
    "ChartPatternDefinitionModel",
    "DetectedChartPattern",
    "ChartPatternAnchor",
    "ChartPatternBoundary",
    "ChartPatternLifecycleEvent",
    "ChartPatternDetectionJob",
    "ChartPatternQualityReport",
    "PaperAccount",
    "PaperOrder",
    "PaperFill",
    "PaperPosition",
    "PaperTrade",
    "PaperDailySummary",
    "PaperPositionEvent",
]
