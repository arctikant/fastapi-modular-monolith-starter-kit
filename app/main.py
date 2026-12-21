from contextlib import AsyncExitStack, asynccontextmanager

import redis.asyncio as redis
from fastapi import FastAPI
from starlette.middleware.cors import CORSMiddleware

# This import is necessary to proper loading of listeners
from app.bootstrap import listeners  # noqa: F401
from app.bootstrap.routers import router_v1
from app.core.api import ConfigurableRateLimiter, configure_problem_openapi
from app.core.configs import app_config
from app.core.db.session import engine
from app.core.exception_handlers import ExceptionHandlers
from app.core.health import health_router
from app.core.middlewares import REQUEST_ID_HEADER, LoggingMiddleware
from app.core.queue import close_queue, init_queue
from app.core.services.cache import close_cache_service, init_cache_service
from app.core.services.storage import close_storage_service


# Make necessary actions on app startup and shutdown
@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    # Initialization and shutdown of core services (DB pool, Redis-backed services, storage & queue)
    async with AsyncExitStack() as stack:
        if app_config.ENVIRONMENT != 'testing':
            stack.push_async_callback(engine.dispose)

        redis_client = redis.from_url(
            str(app_config.REDIS_URL),
            socket_connect_timeout=app_config.REDIS_SOCKET_TIMEOUT,
            socket_timeout=app_config.REDIS_SOCKET_TIMEOUT,
        )
        app_instance.state.redis = redis_client
        stack.push_async_callback(redis_client.aclose)
        stack.callback(setattr, app_instance.state, 'redis', None)
        stack.push_async_callback(close_storage_service)

        init_cache_service(redis_client)
        stack.push_async_callback(close_cache_service)

        ConfigurableRateLimiter.init(redis_client)
        stack.callback(ConfigurableRateLimiter.close)

        stack.push_async_callback(close_queue)
        await init_queue()

        yield


# Create FastAPI app
app = FastAPI(
    openapi_url=f'{app_config.API_V1_STR}/openapi.json' if app_config.ENVIRONMENT in ['local', 'staging'] else None,
    lifespan=lifespan,
)

# Register middlewares (LIFO: first added is innermost, last added is outermost)

# API requests logging (innermost)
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

configure_problem_openapi(app)

# Register routers
app.include_router(health_router)
app.include_router(router_v1, prefix=app_config.API_V1_STR)
