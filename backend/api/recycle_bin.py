from fastapi import APIRouter,Query
from .. import recycle_bin as store
router=APIRouter(prefix='/recycle-bin')

@router.get('')
def listing(kind:str=Query('all',pattern='^(all|todo|memory)$')):
    return {'items':store.listing(kind),'retention':'manual'}

@router.post('/{identity}/restore')
async def restore(identity:str):return await store.restore(identity)

@router.delete('/{identity}')
async def purge(identity:str):return await store.purge(identity)
