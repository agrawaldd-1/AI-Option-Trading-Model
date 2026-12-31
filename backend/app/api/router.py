from fastapi import APIRouter

from app.api.v1.backtesting import router as backtesting_router
from app.api.v1.broker import router as broker_router
from app.api.v1.chart_patterns import router as chart_patterns_router
from app.api.v1.features import router as features_router
from app.api.v1.health import router as health_router
from app.api.v1.live import router as live_router
from app.api.v1.market_context import router as market_context_router
from app.api.v1.market_data import router as market_data_router
from app.api.v1.ml import router as ml_router
from app.api.v1.news_events import events_router, news_router
from app.api.v1.notifications import router as notifications_router
from app.api.v1.options import router as options_router
from app.api.v1.paper import router as paper_router
from app.api.v1.patterns import router as patterns_router
from app.api.v1.risk import router as risk_router
from app.api.v1.scheduler import router as scheduler_router
from app.api.v1.setups import router as setups_router
from app.api.v1.strategies import router as strategies_router
from app.api.v1.structure import router as structure_router
from app.api.v1.technical_analysis import router as technical_analysis_router
from app.api.v1.volatility import router as volatility_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(market_data_router)
api_router.include_router(technical_analysis_router)
api_router.include_router(features_router)
api_router.include_router(patterns_router)
api_router.include_router(structure_router)
api_router.include_router(setups_router)
api_router.include_router(chart_patterns_router)
api_router.include_router(options_router)
api_router.include_router(volatility_router)
api_router.include_router(news_router)
api_router.include_router(events_router)
api_router.include_router(market_context_router)
api_router.include_router(strategies_router)
api_router.include_router(ml_router)
api_router.include_router(risk_router)
api_router.include_router(paper_router)
api_router.include_router(backtesting_router)
api_router.include_router(broker_router)
api_router.include_router(live_router)
api_router.include_router(notifications_router)
api_router.include_router(scheduler_router)
