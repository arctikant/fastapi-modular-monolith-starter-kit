from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import DBSessionDep
from app.modules.jobs.models import Job
from app.modules.jobs.repositories import JobRepository
from app.modules.jobs.services import JobService


def get_job_repository(db: DBSessionDep) -> JobRepository:
    return JobRepository(db=db, model=Job)


JobRepositoryDep = Annotated[JobRepository, Depends(get_job_repository)]


def get_job_service(job_repo: JobRepositoryDep) -> JobService:
    return JobService(job_repo=job_repo)


JobServiceDep = Annotated[JobService, Depends(get_job_service)]


def build_job_service(session: AsyncSession) -> JobService:
    repo = JobRepository(db=session, model=Job)
    return JobService(job_repo=repo)
