// Desktop shutdown guard. Never submit forms or store secrets on the user's behalf.
import { toast } from './ui.js';

export function initDesktop() {
  const dirty = new Map(), extra = new Set();
  const before = new WeakMap();
  let dialog = null;
  const editable = node => node?.matches?.('input:not([type=hidden]):not([type=search]),textarea,select,[contenteditable="true"]')
    && !node.readOnly && !node.closest('.account-gate,#desktop-exit-dialog');
  const value = node => node.type === 'checkbox' || node.type === 'radio' ? node.checked
    : node.type === 'file' ? [...node.files].map(f => f.name).join('\n')
    : node.isContentEditable ? node.textContent : node.value;
  const remember = event => {
    if (editable(event.target) && !dirty.has(event.target)) before.set(event.target, value(event.target));
  };
  for (const type of ['focusin', 'pointerdown', 'keydown', 'beforeinput']) document.addEventListener(type, remember, true);
  for (const type of ['input', 'change']) document.addEventListener(type, event => {
    const node = event.target;
    if (!editable(node)) return;
    if (!dirty.has(node)) dirty.set(node, before.has(node) ? before.get(node) : node.defaultValue ?? '');
    if (value(node) === dirty.get(node)) dirty.delete(node);
  }, true);
  window.pmMarkClean = (root = document) => {
    for (const node of dirty.keys()) if (root === node || root.contains(node)) dirty.delete(node);
    for (const node of extra) if (root === node || root.contains(node)) extra.delete(node);
    const nodes = root.querySelectorAll?.('input,textarea,select') || [];
    for (const node of nodes) before.set(node, value(node));
    if (editable(root)) before.set(root, value(root));
  };
  window.pmMarkDirty = root => { if (root) extra.add(root); };
  document.addEventListener('reset', event => queueMicrotask(() => window.pmMarkClean(event.target)), true);
  function unsaved() {
    for (const [node, original] of dirty) if (!node.isConnected || value(node) === original) dirty.delete(node);
    for (const node of extra) if (!node.isConnected) extra.delete(node);
    return dirty.size || extra.size;
  }
  window.pmHasUnsaved = root => [...dirty.keys(), ...extra].some(node => node.isConnected && (root === node || root.contains(node)));
  window.pmCancelDesktopExit = () => {
    document.documentElement.inert = false;
    dialog?.close('cancel');
  };
  window.pmPrepareDesktopExit = async () => {
    if (dialog) return false;
    try {
      if (window.pmDailyReminderPending?.()) throw new Error('请先查看每日待办提醒，并手动点击“我已查看”');
      if (window.pmTodoAlarmPending?.()) throw new Error('有最高重要级闹钟待确认，请先查看并确认已知晓');
      if (window.pmPendingTasks?.().length) throw new Error('请等待任务完成或先取消：' + window.pmPendingTasks().join('、'));
      const frame = document.querySelector('iframe[src*="resume"]');
      await frame?.contentWindow?.pmFlushAccount?.();
      if (unsaved()) {
        const allow = await new Promise(resolve => {
          dialog = document.createElement('dialog');
          dialog.id = 'desktop-exit-dialog'; dialog.className = 'agent-card';
          dialog.setAttribute('aria-labelledby', 'desktop-exit-title');
          dialog.innerHTML = `<h2 id="desktop-exit-title">退出前还有未保存的内容</h2><p>可以返回软件保存，也可以放弃这些编辑并退出；取消后本次安装不会继续。</p><div class="agent-actions"><button type="button" data-choice="save" class="sb-btn primary" autofocus>返回保存</button><button type="button" data-choice="discard" class="sb-btn">放弃并退出</button><button type="button" data-choice="cancel" class="sb-btn">取消</button></div>`;
          document.body.append(dialog);
          const node = dialog;
          let settled = false;
          const settle = choice => {
            if (settled) return;
            settled = true;
            clearTimeout(timer);
            node.close(); node.remove(); dialog = null;
            if (choice === 'save') {
              toast('本次退出已取消，请保存内容后重新运行安装包。', 'warn');
              const first = dirty.keys().next().value;
              const view = first?.closest('.view');
              if (view) window.switchView?.(view.id.replace('view-', ''), '', true);
              first?.focus();
            }
            resolve(choice === 'discard');
          };
          dialog.addEventListener('click', event => {
            const button = event.target.closest('[data-choice]');
            if (button) settle(button.dataset.choice);
          });
          const timer = setTimeout(() => settle('cancel'), 220000);
          dialog.addEventListener('cancel', event => { event.preventDefault(); settle('cancel'); });
          dialog.addEventListener('close', () => settle('cancel'), {once: true});
          dialog.showModal();
        });
        if (!allow) return false;
      }
      document.documentElement.inert = true;
      return true;
    } catch (error) {
      toast('暂不能退出：' + error.message, 'err');
      return false;
    }
  };
}

export async function loadStartupSetting() {
  const input = document.getElementById('desktop-autostart');
  const status = document.getElementById('desktop-startup-status');
  if (!input || input.dataset.saving) return;
  try {
    const response = await fetch('/api/desktop/startup');
    if (!response.ok) throw new Error('无法读取开机运行设置');
    const data = await response.json();
    input.checked = data.enabled; input.disabled = !data.available;
    status.textContent = data.available ? '开启后，开机登录 Windows 会自动检查每日待办；查看并确认后，当天不再重复弹出。首次使用每日提醒时会自动开启此项。' : '此选项仅在 Windows 安装版中可用；源码模式会在打开页面时显示每日提醒。';
  } catch (error) { input.disabled = true; status.textContent = error.message; }
  if (input.dataset.bound) return;
  input.dataset.bound = 'true';
  input.addEventListener('change', async () => {
    const enabled = input.checked;
    input.dataset.saving = 'true'; input.disabled = true;
    try {
      const response = await fetch('/api/desktop/startup', {method: 'PUT',
        headers: {'content-type': 'application/json'}, body: JSON.stringify({enabled})});
      if (!response.ok) throw new Error((await response.json()).detail || '设置未保存');
      window.pmMarkClean?.(input);
      toast(enabled ? '已开启开机自动运行' : '已关闭开机自动运行', 'ok');
    } catch (error) { input.checked = !enabled; toast(error.message, 'err'); }
    finally { input.disabled = false; delete input.dataset.saving; }
  });
}
