"""Dynamic planning has no target length; limits bound each human-started run."""
from .config import config


def limits():
    value=config.settings.get('agent',{})
    return {'max_steps':max(1,min(5000,int(value.get('max_steps',200)))),
            'timeout_seconds':max(10,min(86400,int(value.get('timeout_seconds',1800))))}


def reset(task):
    task['safety']={**limits(),'steps':0,'elapsed_seconds':0}
    task.pop('safety_exhausted',None)


def ensure(task):
    if not isinstance(task.get('safety'),dict): reset(task)
    return task['safety']


def pause(task,reason):
    from . import job_agent as jobs
    task.update(status='paused',phase='paused',safety_exhausted=reason,
                error='达到最大规划步数，进度已保存，点击继续可获得新预算' if reason=='steps'
                else '达到总运行时间上限，进度已保存；请先检查工具是否部分完成，再继续')
    jobs.event(task,'safety',task['error'])
