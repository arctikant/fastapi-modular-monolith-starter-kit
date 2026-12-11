from fastapi import APIRouter

from app.account import router_v1 as account_router_v1
from app.core.files.routes import router as files_router
from app.core.jobs.routes import router as jobs_router

router_v1 = APIRouter()
router_v1.include_router(account_router_v1, prefix='/account')
router_v1.include_router(jobs_router, prefix='/jobs', tags=['jobs'])
router_v1.include_router(files_router, prefix='/storage', tags=['storage'])
