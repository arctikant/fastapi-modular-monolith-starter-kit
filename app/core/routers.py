from fastapi import APIRouter

from app.account import router_v1 as account_router_v1

router_v1 = APIRouter()
router_v1.include_router(account_router_v1, prefix='/account')
