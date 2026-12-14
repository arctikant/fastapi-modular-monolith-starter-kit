from contextlib import asynccontextmanager

import redis.asyncio as redis
from fastapi import FastAPI
from fastapi_events.handlers.local import local_handler
from fastapi_events.middleware import EventHandlerASGIMiddleware
from starlette.middleware.cors import CORSMiddleware

# This import is necessary to proper loading of listeners
from app.core import listeners  # noqa: F401
from app.core.api import ConfigurableRateLimiter
from app.core.configs import app_config
from app.core.exception_handlers import ExceptionHandlers
from app.core.middlewares import REQUEST_ID_HEADER, LoggingMiddleware
from app.core.routers import router_v1
from app.core.services.storage import close_storage_service


# Make necessary actions on app startup and shutdown
@asynccontextmanager
async def lifespan(app_instance: FastAPI):  # noqa: ARG001
    # Initialization and shutdown of ConfigurableRateLimiter with redis backend
    redis_client = redis.from_url(app_config.redis_url)
    ConfigurableRateLimiter.init(redis_client)
    try:
        yield
    finally:
        ConfigurableRateLimiter.close()
        try:
            await close_storage_service()
        finally:
            await redis_client.aclose()


# Create FastAPI app
app = FastAPI(
    openapi_url=f'{app_config.API_V1_STR}/openapi.json' if app_config.ENVIRONMENT in ['local', 'staging'] else None,
    lifespan=lifespan,
)

# Register middlewares (LIFO: first added is innermost, last added is outermost)

# Registering events local handler (innermost so listeners inherit bound logging context)
app.add_middleware(EventHandlerASGIMiddleware, handlers=[local_handler])

# API requests logging
app.add_middleware(LoggingMiddleware)

# Set all CORS enabled origins (outermost)
if app_config.BACKEND_CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[str(origin).strip('/') for origin in app_config.BACKEND_CORS_ORIGINS],
        allow_credentials=True,
        allow_methods=['*'],
        allow_headers=['*'],
        expose_headers=['Retry-After', REQUEST_ID_HEADER],
    )

# Register exception handlers

for exception_class, handler in ExceptionHandlers.get_handlers().items():
    app.add_exception_handler(exception_class, handler)

# Register routers
app.include_router(router_v1, prefix=app_config.API_V1_STR)
