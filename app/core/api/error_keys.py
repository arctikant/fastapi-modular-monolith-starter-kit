from enum import StrEnum


class ErrorKey(StrEnum):
    # Permissions
    PERMISSION_ACTION_NOT_ALLOWED = 'permission.action_not_allowed'

    # Jobs
    JOB_NOT_FOUND = 'job.not_found'

    # Files
    FILE_NOT_FOUND = 'file.not_found'
    FILE_INVALID_TYPE = 'file.invalid_type'
    FILE_EXPIRED = 'file.expired'
    FILE_NOT_UPLOADED = 'file.not_uploaded'
    FILE_SIZE_OUT_OF_RANGE = 'file.size_out_of_range'
    FILE_SIZE_EXCEEDED = 'file.size_exceeded'
    FILE_INVALID_EXTENSION = 'file.invalid_extension'
    FILE_INVALID_CONTENT_TYPE = 'file.invalid_content_type'

    # Core
    COMMON_NOT_FOUND = 'common.not_found'
    COMMON_NOT_AUTHORIZED = 'common.not_authorized'
    COMMON_VALIDATION_ERROR = 'common.validation_error'
    COMMON_INTERNAL_ERROR = 'common.internal_error'
    COMMON_RATE_LIMITED = 'common.rate_limited'


class JobErrorKey(StrEnum):
    ENQUEUE_FAILED = 'enqueue_failed'
