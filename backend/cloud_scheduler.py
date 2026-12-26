"""One bounded scheduler in the single-process cloud service."""
import asyncio
import logging
import os
from . import accounts,mobile_workspace
from .runtime_paths import account_scope

log=logging.getLogger(__name__)

def tick_all():
    for account in accounts.accounts():
        try:
            with account_scope(account['id']):
                mobile_workspace.tick()
                from .data_center import daily_if_enabled
                daily_if_enabled()
        except Exception:log.exception('云端提醒调度失败，下一次继续重试')

async def run():
    while True:
        await asyncio.to_thread(tick_all)
        await asyncio.sleep(30)

def start():
    return asyncio.create_task(run(),name='cloud-reminders') if os.getenv('PM_CLOUD_SCHEDULER')=='1' else None
