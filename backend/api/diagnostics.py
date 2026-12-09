from fastapi import APIRouter
from fastapi.responses import Response
from .. import diagnostics

router=APIRouter(prefix='/diagnostics')

@router.get('')
async def summary():
    return diagnostics.snapshot()


@router.get('/ai-usage')
async def ai_usage():
    from .. import ai_governance
    return ai_governance.summary()

@router.get('/export')
async def export():
    return Response(diagnostics.export_zip(),media_type='application/zip',headers={'Content-Disposition':'attachment; filename="PersonalMemory-diagnostics.zip"'})
