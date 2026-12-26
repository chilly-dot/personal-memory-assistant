"""Account-scoped, bounded live display state. Tool execution still requires full validation."""
from .runtime_paths import ScopedDict
buffers=ScopedDict()
def begin(task,store=None):
    buffers[task['id']]={'reasoning':task.get('reasoning',''),'answer':'','round':task['calls']}
    while len(buffers)>20:buffers.pop(next(iter(buffers)))
    from .stream_journal import preview
    if store is None:
        from .agent_store import TaskStore
        store=TaskStore()
    preview(store,task,{'reasoning':task.get('reasoning',''),'answer':''},reset=True)
def update(task,value,baseline,store=None):
    buffers[task['id']]={'reasoning':(baseline+value['reasoning'])[-64000:],'answer':value['answer'][-64000:],'round':task['calls']}
    from .stream_journal import preview
    if store is None:
        from .agent_store import TaskStore
        store=TaskStore()
    preview(store,task,value,baseline)
