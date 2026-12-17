from enum import IntEnum, StrEnum


class JobStatus(IntEnum):
    PENDING = 1
    RUNNING = 2
    COMPLETED = 3
    FAILED = 4
    CANCELLED = 5


class JobErrorKey(StrEnum):
    NOT_FOUND = 'job.not_found'
    ENQUEUE_FAILED = 'job.enqueue_failed'
