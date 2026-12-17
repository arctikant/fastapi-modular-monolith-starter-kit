from uuid import UUID

from fastapi import APIRouter
from fastapi import status as http_status

from app.account import ActiveUser
from app.core.api import problem_responses
from app.jobs.deps import JobServiceDep
from app.jobs.schemas import JobResponse

router = APIRouter(responses=problem_responses(http_status.HTTP_401_UNAUTHORIZED))


@router.get('/{external_id}', responses=problem_responses(http_status.HTTP_404_NOT_FOUND))
async def get_job(
    external_id: UUID,
    user: ActiveUser,
    job_service: JobServiceDep,
) -> JobResponse:
    job = await job_service.get_by_external_id(external_id=external_id, user_id=user.id)
    return JobResponse.model_validate(job)
