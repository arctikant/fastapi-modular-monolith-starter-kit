import asyncio

from app.account.config import account_config
from app.account.dependencies.repositories import get_user_repository
from app.account.models.user import UserStatus
from app.account.repositories.user import UserRepository
from app.account.schemas.user import UserCreate
from app.core.db import get_session
from app.core.deps import logger


async def create_first_user(user_repo: UserRepository) -> None:
    user = await user_repo.get_by_email(account_config.FIRST_USER_EMAIL)
    if not user:
        user_data = UserCreate(
            username='Admin',
            email=account_config.FIRST_USER_EMAIL,
            password=account_config.FIRST_USER_PASSWORD,
            status_id=UserStatus.ACTIVE,
        )
        user_repo.create(user_data)
        await user_repo.commit()


async def main() -> None:
    await logger.a_info('database_seeding_started')
    async for db in get_session():
        await create_first_user(get_user_repository(db))
        break
    await logger.a_info('database_seeding_finished')


if __name__ == '__main__':
    asyncio.run(main())
