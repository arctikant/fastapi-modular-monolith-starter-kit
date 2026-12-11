from enum import IntEnum


class FileStatus(IntEnum):
    INIT = 1
    SUCCESS = 2


class FileType(IntEnum):
    """Register application-specific file types here (unique integer IDs)."""
