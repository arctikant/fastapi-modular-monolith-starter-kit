from enum import IntEnum, StrEnum


class FileStatus(IntEnum):
    INIT = 1
    SUCCESS = 2


class FileErrorKey(StrEnum):
    NOT_FOUND = 'file.not_found'
    INVALID_TYPE = 'file.invalid_type'
    EXPIRED = 'file.expired'
    NOT_UPLOADED = 'file.not_uploaded'
    SIZE_OUT_OF_RANGE = 'file.size_out_of_range'
    SIZE_EXCEEDED = 'file.size_exceeded'
    INVALID_EXTENSION = 'file.invalid_extension'
    INVALID_CONTENT_TYPE = 'file.invalid_content_type'
