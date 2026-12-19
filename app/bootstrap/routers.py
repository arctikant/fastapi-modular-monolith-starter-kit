from fastapi import APIRouter

from app.modules.account import router_v1 as account_router_v1
from app.modules.files import router_v1 as files_router_v1
from app.modules.jobs import router_v1 as jobs_router_v1

router_v1 = APIRouter()
router_v1.include_router(account_router_v1, prefix='/account')
router_v1.include_router(jobs_router_v1, prefix='/jobs', tags=['jobs'])
router_v1.include_router(files_router_v1, prefix='/storage', tags=['storage'])
