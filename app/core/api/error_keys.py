from enum import StrEnum


class ErrorKey(StrEnum):
    # Auth & Account
    AUTH_INVALID_CREDENTIALS = 'auth.invalid_credentials'
    AUTH_INVALID_REFRESH_TOKEN = 'auth.invalid_refresh_token'
    AUTH_REGISTRATION_DISABLED = 'auth.registration_disabled'
    AUTH_REGISTRATION_CONFLICT = 'auth.registration_conflict'
    AUTH_INVALID_VERIFICATION_TOKEN = 'auth.invalid_verification_token'
    AUTH_VERIFICATION_TOKEN_EXPIRED = 'auth.verification_token_expired'
    AUTH_USER_NOT_FOUND = 'auth.user_not_found'
    AUTH_EMAIL_IN_USE = 'auth.email_in_use'
    AUTH_USERNAME_IN_USE = 'auth.username_in_use'
    AUTH_INCORRECT_CURRENT_PASSWORD = 'auth.incorrect_current_password'
    AUTH_NO_PENDING_EMAIL = 'auth.no_pending_email'
    AUTH_USER_ALREADY_VERIFIED = 'auth.user_already_verified'
    AUTH_VERIFICATION_RATE_LIMITED = 'auth.verification_rate_limited'
    AUTH_PASSWORD_RESTORE_UNAVAILABLE = 'auth.password_restore_unavailable'
    AUTH_INVALID_RESET_TOKEN = 'auth.invalid_reset_token'
    AUTH_RESET_TOKEN_EXPIRED = 'auth.reset_token_expired'
    AUTH_INVALID_ACCESS_TOKEN = 'auth.invalid_access_token'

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
