from fastapi import APIRouter

from app.api.v1.chart_patterns import router as chart_patterns_router
from app.api.v1.features import router as features_router
from app.api.v1.health import router as health_router
from app.api.v1.market_data import router as market_data_router
from app.api.v1.options import router as options_router
from app.api.v1.patterns import router as patterns_router
from app.api.v1.setups import router as setups_router
from app.api.v1.structure import router as structure_router
from app.api.v1.technical_analysis import router as technical_analysis_router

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
