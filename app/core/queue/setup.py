from taskiq import AsyncBroker, InMemoryBroker, TaskiqEvents, TaskiqScheduler, TaskiqState
from taskiq.schedule_sources import LabelScheduleSource
from taskiq.serializers import JSONSerializer
from taskiq_redis import RedisAsyncResultBackend, RedisStreamBroker

from app.core.configs import app_config
from app.core.db.session import engine
from app.core.services.cache import close_cache_service
from app.core.services.log import get_log_service
from app.core.services.storage import close_storage_service

QUEUE_STREAM_MAXLEN = 10_000
QUEUE_XREAD_BLOCK_MS = 2_000
QUEUE_XREAD_COUNT = 1
QUEUE_IDLE_TIMEOUT_MS = 300_000
QUEUE_UNACK_LOCK_TIMEOUT_SECONDS = 30.0
QUEUE_RESULT_TTL_SECONDS = 3_600
QUEUE_STREAM_SOCKET_TIMEOUT_BUFFER_SECONDS = 1.0


def build_broker(
    *,
    environment: str | None = None,
    broker_url: str | None = None,
    result_backend_url: str | None = None,
    socket_timeout: float | None = None,
) -> AsyncBroker:
    """Build the configured Taskiq broker for the active environment."""
    resolved_env = environment if environment is not None else app_config.ENVIRONMENT
    if resolved_env == 'testing':
        return InMemoryBroker()

    resolved_broker_url = broker_url if broker_url is not None else str(app_config.QUEUE_REDIS_BROKER_URL)
    resolved_backend_url = (
        result_backend_url if result_backend_url is not None else str(app_config.QUEUE_REDIS_RESULT_BACKEND)
    )
    resolved_timeout = socket_timeout if socket_timeout is not None else app_config.REDIS_SOCKET_TIMEOUT
    stream_socket_timeout = QUEUE_XREAD_BLOCK_MS / 1000 + resolved_timeout + QUEUE_STREAM_SOCKET_TIMEOUT_BUFFER_SECONDS

    stream_broker = RedisStreamBroker(
        url=resolved_broker_url,
        consumer_id='0',
        xread_block=QUEUE_XREAD_BLOCK_MS,
        xread_count=QUEUE_XREAD_COUNT,
        idle_timeout=QUEUE_IDLE_TIMEOUT_MS,
        maxlen=QUEUE_STREAM_MAXLEN,
        approximate=True,
        unacknowledged_lock_timeout=QUEUE_UNACK_LOCK_TIMEOUT_SECONDS,
        socket_connect_timeout=resolved_timeout,
        # Must exceed xread_block so idle XREADGROUP calls do not trip socket read timeouts.
        socket_timeout=stream_socket_timeout,
    )
    stream_broker.with_result_backend(
        RedisAsyncResultBackend(
            redis_url=resolved_backend_url,
            result_ex_time=QUEUE_RESULT_TTL_SECONDS,
            serializer=JSONSerializer(),
            socket_connect_timeout=resolved_timeout,
            socket_timeout=resolved_timeout,
        )
    )
    return stream_broker


broker: AsyncBroker = build_broker()

scheduler = TaskiqScheduler(
    broker=broker,
    sources=[LabelScheduleSource(broker)],
)


def _should_manage_client_broker() -> bool:
    return not broker.is_worker_process and not broker.is_scheduler_process and not isinstance(broker, InMemoryBroker)


async def init_queue() -> None:
    """Initialize the Taskiq broker client resources outside worker/scheduler processes."""
    if _should_manage_client_broker():
        await broker.startup()


async def close_queue() -> None:
    """Shutdown the Taskiq broker client resources outside worker/scheduler processes."""
    if _should_manage_client_broker():
        await broker.shutdown()


@broker.on_event(TaskiqEvents.WORKER_SHUTDOWN)
async def _close_services_on_worker_shutdown(state: TaskiqState) -> None:  # noqa: ARG001
    for name, cleanup in (
        ('cache', close_cache_service),
        ('storage', close_storage_service),
        ('db_engine', engine.dispose),
    ):
        try:
            await cleanup()
        except Exception:
            await get_log_service().a_exception('worker_shutdown_cleanup_failed', service=name)
