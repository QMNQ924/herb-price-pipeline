from collections.abc import Callable
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from herb_price_pipeline.api.errors import ApiError, error_payload
from herb_price_pipeline.api.health import router as health_router


def create_app(session_factory: Callable[[], Any] | None = None) -> FastAPI:
    application = FastAPI(title="中药材行情分析与预测平台")
    if session_factory is not None:
        application.state.session_factory = session_factory

    @application.exception_handler(ApiError)
    async def handle_api_error(_request: Request, error: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=error.status_code,
            content=error_payload(error),
        )

    application.include_router(health_router)
    return application


app = create_app()
