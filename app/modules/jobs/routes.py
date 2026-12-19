from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi import status as http_status

from app.core.api import ConfigurableRateLimiter, RateLimitPreset, problem_responses
from app.modules.account import ActiveUser
from app.modules.jobs.deps import JobServiceDep
from app.modules.jobs.schemas import JobResponse

router = APIRouter(
    dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.READ))],
    responses=problem_responses(http_status.HTTP_401_UNAUTHORIZED, http_status.HTTP_429_TOO_MANY_REQUESTS),
)


@router.get('/{external_id}', responses=problem_responses(http_status.HTTP_404_NOT_FOUND))
async def get_job(
    external_id: UUID,
    user: ActiveUser,
    job_service: JobServiceDep,
) -> JobResponse:
    job = await job_service.get_by_external_id(external_id=external_id, user_id=user.id)
    return JobResponse.model_validate(job)
