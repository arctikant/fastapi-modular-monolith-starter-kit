from taskiq import AsyncBroker, InMemoryBroker, TaskiqScheduler
from taskiq.schedule_sources import LabelScheduleSource
from taskiq_redis import ListQueueBroker, RedisAsyncResultBackend

from app.core.configs import app_config

broker: AsyncBroker

if app_config.ENVIRONMENT == 'testing':
    broker = InMemoryBroker()
else:
    # Redis>=7/8 defaults socket_timeout to 5s, which aborts Taskiq's blocking BRPOP listen().
    broker = ListQueueBroker(url=app_config.QUEUE_REDIS_BROKER_URL, socket_timeout=None)
    broker.with_result_backend(RedisAsyncResultBackend(app_config.QUEUE_REDIS_RESULT_BACKEND))

scheduler = TaskiqScheduler(
    broker=broker,
    sources=[LabelScheduleSource(broker)],
)
