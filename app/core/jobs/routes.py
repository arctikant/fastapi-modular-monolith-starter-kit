from uuid import UUID

from fastapi import APIRouter

from app.account import ActiveUser
from app.core.api import Response
from app.core.jobs.deps import JobServiceDep
from app.core.jobs.schemas import JobResponse

router = APIRouter()


@router.get('/{external_id}')
async def get_job(
    external_id: UUID,
    user: ActiveUser,
    job_service: JobServiceDep,
) -> Response[JobResponse]:
    job = await job_service.get_by_external_id(external_id=external_id, user_id=user.id)
    return Response(data=JobResponse.model_validate(job))
