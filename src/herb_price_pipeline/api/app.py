from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from threading import Lock

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from herb_price_pipeline.api.catalog import router as catalog_router
from herb_price_pipeline.api.errors import ApiError, error_payload
from herb_price_pipeline.api.health import router as health_router
from herb_price_pipeline.api.pricing import router as pricing_router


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

    application.include_router(health_router)
    application.include_router(catalog_router)
    application.include_router(pricing_router)
    return application


app = create_app()
