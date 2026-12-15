from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel

_MISSING = object()


class CacheServiceInterface(ABC):
    @abstractmethod
    async def get(self, key: str, default: Any = None, *, model: type[BaseModel] | None = None) -> Any:
        raise NotImplementedError

    @abstractmethod
    async def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        raise NotImplementedError

    @abstractmethod
    async def delete(self, key: str) -> None:
        raise NotImplementedError

    @abstractmethod
    async def delete_by_prefix(self, prefix: str) -> int:
        raise NotImplementedError

    @abstractmethod
    async def exists(self, key: str) -> bool:
        raise NotImplementedError

    async def get_or_set[T](
        self,
        key: str,
        ttl: int,
        factory: Callable[[], Awaitable[T]],
        *,
        model: type[BaseModel] | None = None,
    ) -> T:
        if ttl <= 0:
            raise ValueError('ttl must be a positive integer')

        cached = await self.get(key, default=_MISSING, model=model)
        if cached is not _MISSING:
            return cached

        result = await factory()
        if result is not None:
            await self.set(key=key, value=result, ttl=ttl)
        return result
