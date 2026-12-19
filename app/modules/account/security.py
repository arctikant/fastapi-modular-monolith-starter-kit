import asyncio
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from passlib.context import CryptContext

from app.modules.account.config import account_config
from app.modules.account.schemas.token import AccessToken

pwd_context = CryptContext(schemes=['argon2', 'bcrypt'], deprecated='auto')


async def hash_password(password: str) -> str:
    return await asyncio.to_thread(pwd_context.hash, password)


async def verify_password(password: str, hashed_password: str | None) -> bool:
    if not hashed_password:
        return False
    return await asyncio.to_thread(pwd_context.verify, password, hashed_password)


def hash_token(token: str) -> str:
    return hmac.new(
        account_config.JWT_SECRET_KEY.encode('utf-8'),
        token.encode('utf-8'),
        hashlib.sha256,
    ).hexdigest()


def verify_token_hash(token: str, hashed_token: str) -> bool:
    return hmac.compare_digest(hash_token(token), hashed_token)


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
    return secrets.token_hex(length)
