"""Read/check never executes an action; only the user's confirm route can create a todo."""
from fastapi import APIRouter, HTTPException
from ..proactive import suggestions, SuggestionSettings
from ..todos import TodoInput
from .attachments import canonicalize_attachments

router=APIRouter(prefix='/suggestions')


@router.get('')
def snapshot():return suggestions.snapshot()


@router.post('/check')
async def check():return await suggestions.check()


@router.get('/settings')
def settings():return suggestions.settings()


@router.patch('/settings')
def configure(value:SuggestionSettings):return suggestions.configure(value.model_dump())


@router.get('/{identity}/evidence')
def evidence(identity:str):
    try:return suggestions.evidence(identity)
    except KeyError:raise HTTPException(404,'建议不存在') from None


@router.post('/{identity}/dismiss')
def dismiss(identity:str):
    try:return suggestions.dismiss(identity)
    except KeyError:raise HTTPException(404,'建议不存在') from None


@router.post('/{identity}/accept',status_code=201)
def accept(identity:str,value:TodoInput):
    try:
        value.attachments=canonicalize_attachments(value.attachments)
        return suggestions.accept(identity,value.model_dump())
    except KeyError:raise HTTPException(404,'建议不存在') from None
    except ValueError as exc:raise HTTPException(409,str(exc)) from exc
