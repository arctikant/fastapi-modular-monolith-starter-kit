import asyncio
import re
import time
import uuid
from typing import Any

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.deps import logger

REQUEST_ID_HEADER = 'X-Request-ID'
DEFAULT_QUIET_PATHS: frozenset[str] = frozenset({'/health', '/ready'})
_REQUEST_ID_HEADER_BYTES = REQUEST_ID_HEADER.lower().encode('latin-1')
_VALID_REQUEST_ID_RE = re.compile(r'^[A-Za-z0-9._-]{1,128}$')


class LoggingMiddleware:
    """Pure ASGI request logging middleware with request-ID correlation."""

    def __init__(self, app: ASGIApp, *, quiet_paths: frozenset[str] = DEFAULT_QUIET_PATHS) -> None:
        self.app = app
        self._quiet_paths = quiet_paths

    def _resolve_request_id(self, scope: Scope) -> str:
        for name, value in scope.get('headers', ()):
            if name.lower() == _REQUEST_ID_HEADER_BYTES:
                candidate = value.decode('latin-1').strip()
                if _VALID_REQUEST_ID_RE.fullmatch(candidate):
                    return candidate
                break

        return str(uuid.uuid4())

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return

        request_id = self._resolve_request_id(scope)
        # Expose request_id on scope state so routes and outer exception handlers can read it.
        scope.setdefault('state', {})['request_id'] = request_id

        start_time = time.perf_counter()
        finished_at: float | None = None
        status_code: int | None = None
        aborted = False
        failed = False

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, finished_at
            msg_type = message['type']
            if msg_type == 'http.response.start':
                status_code = message['status']
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)
            if msg_type == 'http.response.body' and not message.get('more_body', False) and finished_at is None:
                # Capture client-perceived latency before post-response work (e.g., BackgroundTasks).
                finished_at = time.perf_counter()

        with logger.bind_context(request_id=request_id):
            try:
                await self.app(scope, receive, send_wrapper)
            except asyncio.CancelledError:
                aborted = True
                raise
            except Exception:
                failed = True
                if status_code is None:
                    status_code = 500
                raise
            finally:
                end_time = finished_at if finished_at is not None else time.perf_counter()
                duration_ms = round((end_time - start_time) * 1000, 2)
                # Uvicorn/ASGI already includes root_path in scope['path']; omit query_string to avoid leaking tokens.
                path = scope.get('path', '')
                suppress_log = (
                    path in self._quiet_paths
                    and not aborted
                    and not failed
                    and status_code is not None
                    and status_code < 400
                )
                if not suppress_log:
                    client = scope.get('client')
                    extra: dict[str, Any] = {}
                    if aborted:
                        extra['aborted'] = True
                    if failed:
                        extra['error'] = True

                    # Sync logger.info avoids a per-request thread-pool hop and still runs inside cancelled anyio scopes.
                    logger.info(
                        'request',
                        method=scope.get('method', ''),
                        path=path,
                        status_code=status_code,
                        duration_ms=duration_ms,
                        client_ip=client[0] if client else None,
                        **extra,
                    )
