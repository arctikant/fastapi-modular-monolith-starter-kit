from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import DBSessionDep, QueueServiceDep
from app.core.jobs.models import Job
from app.core.jobs.repository import JobRepository
from app.core.jobs.service import JobService
from app.core.services.queue import get_queue_service


def get_job_repository(db: DBSessionDep) -> JobRepository:
    return JobRepository(db=db, model=Job)


JobRepositoryDep = Annotated[JobRepository, Depends(get_job_repository)]


def get_job_service(
    job_repo: JobRepositoryDep,
    queue_service: QueueServiceDep,
) -> JobService:
    return JobService(job_repo=job_repo, queue_service=queue_service)


JobServiceDep = Annotated[JobService, Depends(get_job_service)]


def build_job_service(session: AsyncSession) -> JobService:
    repo = JobRepository(db=session, model=Job)
    return JobService(job_repo=repo, queue_service=get_queue_service())
