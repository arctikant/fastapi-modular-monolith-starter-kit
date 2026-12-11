import logging.config
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import structlog

from app.core.configs import app_config


def configure_logging(
    *,
    log_handlers: Sequence[str] | str | None = None,
    log_level: str | None = None,
    log_dir: str | Path | None = None,
    environment: str | None = None,
    logger_name: str = 'main',
) -> Any:
    resolved_handlers = app_config.LOG_HANDLERS if log_handlers is None else log_handlers
    if isinstance(resolved_handlers, str):
        active_handlers = [h.strip() for h in resolved_handlers.split(',') if h.strip()]
    else:
        active_handlers = list(resolved_handlers)
    if not active_handlers:
        active_handlers = ['stream']

    resolved_level = app_config.LOG_LEVEL if log_level is None else log_level
    resolved_env = app_config.ENVIRONMENT if environment is None else environment
    resolved_dir = Path(app_config.LOG_DIR if log_dir is None else log_dir)

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.CallsiteParameterAdder(
            [
                structlog.processors.CallsiteParameter.FILENAME,
                structlog.processors.CallsiteParameter.LINENO,
                structlog.processors.CallsiteParameter.FUNC_NAME,
            ],
            additional_ignores=['app.core.services.log.providers.structlog.service'],
        ),
        structlog.processors.TimeStamper(fmt='iso'),
    ]

    stream_formatter = 'console' if resolved_env in ('local', 'testing') else 'json'

    handlers: dict[str, dict[str, Any]] = {}
    if 'stream' in active_handlers:
        handlers['stream'] = {
            'formatter': stream_formatter,
            'class': 'logging.StreamHandler',
            'stream': 'ext://sys.stderr',
        }

    if 'file' in active_handlers:
        resolved_dir.mkdir(parents=True, exist_ok=True)
        handlers['file'] = {
            'formatter': 'json',
            'class': 'logging.handlers.TimedRotatingFileHandler',
            'filename': str(resolved_dir / 'app.log'),
            'when': 'midnight',
            'utc': True,
            'delay': True,
            'backupCount': 7,
        }

    logging.config.dictConfig(
        {
            'version': 1,
            'disable_existing_loggers': False,
            'formatters': {
                'console': {
                    '()': structlog.stdlib.ProcessorFormatter,
                    'foreign_pre_chain': shared_processors,
                    'processors': [
                        structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                        structlog.dev.ConsoleRenderer(),
                    ],
                },
                'json': {
                    '()': structlog.stdlib.ProcessorFormatter,
                    'foreign_pre_chain': shared_processors,
                    'processors': [
                        structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                        structlog.processors.dict_tracebacks,
                        structlog.processors.JSONRenderer(),
                    ],
                },
            },
            'handlers': handlers,
            'loggers': {
                logger_name: {'handlers': active_handlers, 'level': resolved_level},
            },
        }
    )

    structlog.configure(
        processors=[
            *shared_processors,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    return structlog.get_logger(logger_name)


logger = configure_logging()
