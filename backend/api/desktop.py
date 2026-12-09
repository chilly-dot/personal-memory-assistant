from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, StrictBool
from .. import desktop

router = APIRouter(prefix='/desktop')


class StartupRequest(BaseModel):
    enabled: StrictBool


@router.get('/startup')
def startup():
    return desktop.startup_settings()


@router.put('/startup')
def update_startup(req: StartupRequest):
    try:
        return desktop.set_startup(req.enabled)
    except (ValueError, OSError) as exc:
        raise HTTPException(409, str(exc)) from exc
