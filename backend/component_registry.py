"""Shared by the packager, capability gate and backup service. No plugin imports."""
OPTIONAL = {'life': ('ledger', 'diet'), 'career': ('career',), 'ppt': ('ppt',)}
# Component groups share frontend styles. Keep their historical IDs and paths.
STYLE_GROUPS = {
    'two': ('habits', 'agenda', 'weekly'),
    'three': ('filedesk', 'reviewcards', 'organizer'),
    'four': ('atlas', 'minutes', 'roadmap'),
    'five': ('timeline', 'expiry', 'journal'),
    'six': ('priorities', 'focus', 'playbooks'),
    'seven': ('quicknotes', 'readinglist', 'decisions'),
}
BUILTINS = frozenset(('inbox', *(pid for group in STYLE_GROUPS.values() for pid in group)))
WORKSPACES = BUILTINS | {'ledger'}
CARD_PLUGINS = {'quicknotes':'灵感速记', 'readinglist':'稍后阅读', 'decisions':'决策日志'}
# Only the listed components expose a records.json schema. The module itself
# is still loaded lazily, after the per-profile access check.
RECORD_BACKUPS = {
    **CARD_PLUGINS, 'priorities':'今日三件事', 'focus':'番茄专注完成记录',
    'playbooks':'清单模板', 'journal':'每日复盘及待办关联', 'minutes':'会议纪要及行动项',
    'reviewcards':'复习卡与学习进度', 'habits':'习惯和打卡记录',
    'inbox':'贴入的消息及处理记录', 'ledger':'收支、草稿与预算',
}
BACKUP_OWNERS = {**{pid:pid for pid in RECORD_BACKUPS}, 'diet':'diet', 'resumes':'career', 'presentations':'ppt'}


def asset_owner(rel):
    for pid in WORKSPACES:
        if rel in (f'components/{pid}.js', f'{pid}.css'):
            return pid
    if rel.startswith('assets/diet-reference/'):
        if rel.rsplit('/',1)[-1] in ('logo.png','sidebar-cat.png') or rel.startswith('assets/diet-reference/nav-'):
            return None
        return 'diet'
    if rel.startswith(('components/diet','diet','assets/diet-secondary/')):
        return 'diet'
    if rel.startswith(('components/career','components/resume.js','components/job-agent.','components/interview-agent.',
                       'career','assets/career-reference/','assets/resume-professional.','resume/')):
        return 'career'
    if rel.startswith(('components/ppt','ppt','assets/ppt-')):
        return 'ppt'
