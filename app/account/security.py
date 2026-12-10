import binascii
import os
from datetime import UTC, datetime, timedelta

import jwt
from passlib.context import CryptContext

from app.account.config import account_config
from app.account.schemas.token import AccessToken

pwd_context = CryptContext(schemes=['argon2', 'bcrypt'], deprecated='auto')


def generate_hash(data: str | None) -> str:
    return pwd_context.hash(data)


def verify_hash(data: str, hashed_data: str | None) -> bool:
    return pwd_context.verify(data, hashed_data)


def generate_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    to_encode = data.copy()
    if 'sub' in to_encode and to_encode['sub'] is not None:
        to_encode['sub'] = str(to_encode['sub'])

    if expires_delta:
        expires = datetime.now(UTC) + expires_delta
    else:
        expires = datetime.now(UTC) + timedelta(minutes=30)
    to_encode.update({'exp': expires})

    return jwt.encode(payload=to_encode, key=account_config.JWT_SECRET_KEY, algorithm=account_config.JWT_ALGORITHM)


def decode_access_token(token: str) -> AccessToken:
    # Used separate JWT_SECRET_KEY for auth purpose. By changing the JWT_SECRET_KEY you can invalidate
    # all issued token without impact on whole system
    payload = jwt.decode(
        jwt=token,
        key=account_config.JWT_SECRET_KEY,
        algorithms=[account_config.JWT_ALGORITHM],
        options={'require': ['exp']},
    )

    return AccessToken(**payload)


def generate_token(length: int = 24) -> str:
    return binascii.hexlify(os.urandom(length)).decode('utf-8')
