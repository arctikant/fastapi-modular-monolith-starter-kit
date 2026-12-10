from enum import IntEnum


class UserStatus(IntEnum):
    NOT_VERIFIED = 1
    ACTIVE = 2
    INACTIVE = 3


class TokenType(IntEnum):
    REFRESH = 1
    VERIFICATION = 2
    PASSWORD_RESET = 3
