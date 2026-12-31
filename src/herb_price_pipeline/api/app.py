import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from herb_price_pipeline.api.anomalies import router as anomalies_router
from herb_price_pipeline.api.anomaly_report import router as report_router
from herb_price_pipeline.api.catalog import router as catalog_router
from herb_price_pipeline.api.comparison import router as comparison_router
from herb_price_pipeline.api.dashboard import router as dashboard_router
from herb_price_pipeline.api.errors import (
    ApiError,
    PublicErrorEnvelope,
    error_payload,
)
from herb_price_pipeline.api.exports import router as exports_router
from herb_price_pipeline.api.health import router as health_router
from herb_price_pipeline.api.mining import router as mining_router
from herb_price_pipeline.api.predictions import router as predictions_router
from herb_price_pipeline.api.pricing import router as pricing_router
from herb_price_pipeline.api.research_lab import router as research_lab_router
from herb_price_pipeline.api.source_quotes import comparison_report, router as sources_router


logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    yield
    engine = getattr(application.state, "application_owned_engine", None)
    if engine is not None:
        engine.dispose()


def create_app(session_factory: Callable[[], Session] | None = None) -> FastAPI:
    application = FastAPI(
        title="中药材行情分析与预测平台",
        lifespan=lifespan,
        responses={
            500: {"model": PublicErrorEnvelope},
            503: {"model": PublicErrorEnvelope},
        },
    )
    application.state.session_factory_lock = Lock()
    if session_factory is not None:
        application.state.session_factory = session_factory

    @application.exception_handler(ApiError)
    async def handle_api_error(_request: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content=jsonable_encoder(error_payload(error)),
        )

    @application.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        _request: Request,
        error: RequestValidationError,
    ) -> JSONResponse:
        public_errors: list[dict[str, str]] = []
        for item in error.errors():
            location = item.get("loc", ())
            field_parts = [
                str(part)
                for part in location[1:]
                if isinstance(part, int)
                or (
                    isinstance(part, str)
                    and part.replace("_", "").isalnum()
                    and len(part) <= 64
                )
            ]
            public_errors.append(
                {
                    "field": ".".join(field_parts) or "request",
                    "message": "参数值不正确",
                }
            )
        public_error = ApiError(
            status_code=422,
            code="VALIDATION_ERROR",
            message="请求参数格式不正确",
            details={"errors": public_errors},
        )
        return JSONResponse(
            status_code=public_error.status_code,
            content=jsonable_encoder(error_payload(public_error)),
        )

    @application.exception_handler(SQLAlchemyError)
    async def handle_database_error(
        _request: Request,
        _error: SQLAlchemyError,
    ) -> JSONResponse:
        logger.exception("数据库访问失败")
        public_error = ApiError(
            status_code=503,
            code="DATABASE_UNAVAILABLE",
            message="数据库暂时不可用，请稍后重试",
        )
        return JSONResponse(
            status_code=public_error.status_code,
            content=jsonable_encoder(error_payload(public_error)),
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(
        _request: Request,
        _error: Exception,
    ) -> JSONResponse:
        logger.exception("未处理的服务器异常")
        public_error = ApiError(
            status_code=500,
            code="INTERNAL_SERVER_ERROR",
            message="服务器内部错误，请稍后重试",
        )
        return JSONResponse(
            status_code=public_error.status_code,
            content=jsonable_encoder(error_payload(public_error)),
        )

    application.include_router(health_router)
    application.include_router(catalog_router)
    application.include_router(pricing_router)
    application.include_router(sources_router)
    application.add_api_route("/source-reports/comparison.html", comparison_report, include_in_schema=False)
    application.include_router(anomalies_router)
    application.include_router(report_router)
    application.include_router(exports_router)
    application.include_router(predictions_router)
    application.include_router(comparison_router)
    application.include_router(dashboard_router)
    application.include_router(mining_router)
    application.include_router(research_lab_router)
    return application


app = create_app()
