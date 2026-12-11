from enum import IntEnum


class JobStatus(IntEnum):
    PENDING = 1
    RUNNING = 2
    COMPLETED = 3
    FAILED = 4
    CANCELLED = 5


class JobType(IntEnum):
    """Register application-specific background job types here (unique integer IDs)."""
