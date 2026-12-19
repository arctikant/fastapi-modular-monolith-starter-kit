from datetime import UTC, datetime, timedelta
from uuid import uuid4

import factory

from app.modules.files.enums import FileStatus
from app.modules.files.models import StorageFile
from tests.factories.async_alchemy_factory import AsyncSQLAlchemyModelFactory


class StorageFileFactory(AsyncSQLAlchemyModelFactory):
    class Meta:
        model = StorageFile

    external_id = factory.LazyFunction(uuid4)
    user_id = factory.Sequence(lambda n: n + 1)
    bucket = 'temp-upload'
    path = factory.LazyFunction(lambda: f'uploads/1/{uuid4().hex}.pdf')
    original_name = 'article.pdf'
    content_type = 'application/pdf'
    size_bytes = 1024
    type_id = 1
    status_id = FileStatus.INIT.value
    expires_at = factory.LazyFunction(lambda: datetime.now(UTC) + timedelta(hours=24))
