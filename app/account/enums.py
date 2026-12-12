from enum import IntEnum, StrEnum


class UserStatus(IntEnum):
    NOT_VERIFIED = 1
    ACTIVE = 2
    INACTIVE = 3


class TokenType(IntEnum):
    REFRESH = 1
    VERIFICATION = 2
    PASSWORD_RESET = 3


class AccountErrorKey(StrEnum):
    INVALID_CREDENTIALS = 'auth.invalid_credentials'
    INVALID_REFRESH_TOKEN = 'auth.invalid_refresh_token'
    REGISTRATION_DISABLED = 'auth.registration_disabled'
    REGISTRATION_CONFLICT = 'auth.registration_conflict'
    INVALID_VERIFICATION_TOKEN = 'auth.invalid_verification_token'
    VERIFICATION_TOKEN_EXPIRED = 'auth.verification_token_expired'
    USER_NOT_FOUND = 'auth.user_not_found'
    EMAIL_IN_USE = 'auth.email_in_use'
    USERNAME_IN_USE = 'auth.username_in_use'
    INCORRECT_CURRENT_PASSWORD = 'auth.incorrect_current_password'
    NO_PENDING_EMAIL = 'auth.no_pending_email'
    VERIFICATION_RATE_LIMITED = 'auth.verification_rate_limited'
    INVALID_RESET_TOKEN = 'auth.invalid_reset_token'
    RESET_TOKEN_EXPIRED = 'auth.reset_token_expired'
    INVALID_ACCESS_TOKEN = 'auth.invalid_access_token'
