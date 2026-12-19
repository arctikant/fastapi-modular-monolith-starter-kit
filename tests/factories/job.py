from uuid import uuid4

import factory

from app.modules.jobs.enums import JobStatus
from app.modules.jobs.models import Job
from tests.factories.async_alchemy_factory import AsyncSQLAlchemyModelFactory


class JobFactory(AsyncSQLAlchemyModelFactory):
    class Meta:
        model = Job

    external_id = factory.LazyFunction(uuid4)
    type_id = 1
    status_id = JobStatus.PENDING.value
    meta = factory.LazyFunction(dict)
