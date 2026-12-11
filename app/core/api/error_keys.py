from enum import StrEnum


class ErrorKey(StrEnum):
    # Permissions
    PERMISSION_ACTION_NOT_ALLOWED = 'permission.action_not_allowed'

    # Jobs
    JOB_NOT_FOUND = 'job.not_found'

    # Core
    COMMON_NOT_FOUND = 'common.not_found'
    COMMON_NOT_AUTHORIZED = 'common.not_authorized'
    COMMON_VALIDATION_ERROR = 'common.validation_error'
    COMMON_INTERNAL_ERROR = 'common.internal_error'
    COMMON_RATE_LIMITED = 'common.rate_limited'


class JobErrorKey(StrEnum):
    ENQUEUE_FAILED = 'enqueue_failed'
