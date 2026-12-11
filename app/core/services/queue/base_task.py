from abc import ABC, abstractmethod
from typing import Any, ClassVar


class BaseTask(ABC):
    __schedule__: ClassVar[list[dict[str, Any]]] = []

    @classmethod
    def get_name(cls) -> str:
        """
        Each subclass should define '__task_name__' property
        """
        name = getattr(cls, '__task_name__', None)
        if name is None:
            raise ValueError(f'The task {cls.__name__} does not have a "__task_name__" attribute')

        return name

    @classmethod
    def get_schedule(cls) -> list[dict[str, Any]]:
        """Return schedule definitions declared via ``__schedule__``."""
        return getattr(cls, '__schedule__', None) or []

    @abstractmethod
    def run(self, *args, **kwargs):
        raise NotImplementedError
