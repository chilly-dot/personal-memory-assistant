import { esc } from './ui.js';

export function initCardMerge({ getItems, enabled, refresh }) {
  const body = document.getElementById('lib-body');
  const notice = document.getElementById('memory-merge-status');
  let sourceId = '', dragging = '', pending = false, undoing = false, feedback = null, retry = null;
  let hintDismissed = false;

  const item = id => getItems().find(value => value.id === id);
  const card = id => [...body.querySelectorAll('.mem-card')].find(node => node.dataset.id === id);
  const allowed = id => enabled() && !pending && item(id) && !item(id).metadata?.todo_id && !item(id).metadata?.versioned && !item(id).metadata?.preference;
  const label = value => value?.metadata?.title || value?.text?.slice(0, 30) || '记忆';
  const clearTargets = () => body.querySelectorAll('.merge-target').forEach(node => node.classList.remove('merge-target'));

  function sync() {
    notice.hidden = (!enabled() || hintDismissed) && !sourceId && !pending && !feedback;
    if (sourceId && (!item(sourceId) || item(sourceId).metadata?.versioned || item(sourceId).metadata?.preference)) sourceId = '';
    body.querySelectorAll('.mem-card').forEach(node => {
      node.draggable = Boolean(allowed(node.dataset.id));
      node.classList.toggle('merge-source', node.dataset.id === sourceId || node.dataset.id === dragging);
      node.classList.toggle('merge-pending', pending && retry && [retry.source_id, retry.target_id].includes(node.dataset.id));
      node.querySelector('[data-memory-merge]')?.setAttribute('aria-pressed', String(node.dataset.id === sourceId));
      node.querySelectorAll('[data-memory-merge],[data-memory-undo]').forEach(button => button.disabled = pending);
    });
    const text = pending ? undoing ? '正在恢复两条原记忆，请稍候…' : 'AI 正在整理原文、核对差异并保留附件与来源，请稍候…'
      : sourceId ? `已选择“${label(item(sourceId))}”，点击另一张卡片即可合并；保留目标分类。`
      : feedback?.text || '拖动一张卡片到另一张上合并；也可点击卡片的“合并”后选择目标。';
    notice.innerHTML = `<span class="merge-status-icon${pending ? ' is-working' : ''}" aria-hidden="true">${pending ? '◌' : feedback?.error ? '!' : '✦'}</span><span class="merge-status-text" ${feedback?.error ? 'role="alert"' : 'role="status"'}>${esc(text)}</span><div class="merge-status-actions">${sourceId ? '<button type="button" class="sb-btn" data-merge-cancel>取消选择</button>' : ''}${!pending && feedback?.error && retry ? '<button type="button" class="sb-btn" data-merge-retry>重试</button>' : ''}${!pending && feedback?.result ? '<button type="button" class="sb-btn" data-merge-open>查看合并记忆</button><button type="button" class="sb-btn" data-merge-undo>撤销合并</button>' : ''}${!pending && feedback ? '<button type="button" class="sb-btn" data-merge-dismiss aria-label="关闭合并提示">关闭</button>' : ''}</div>`;
    if (!pending && !sourceId && !feedback) notice.querySelector('.merge-status-actions').innerHTML = '<button type="button" class="sb-btn merge-hint-close" data-merge-hide-hint aria-label="关闭合并说明" title="关闭合并说明">×</button>';
    notice.setAttribute('aria-busy', String(pending));
  }

  async function request(path, payload) {
    const response = await fetch('/api/memory/' + path, {
      method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : '操作未完成，请刷新核对后重试');
    return result;
  }

  async function execute(payload) {
    if (pending) return;
    pending = true; sourceId = dragging = ''; clearTargets(); retry = payload; feedback = null; sync();
    let result;
    try {
      result = await request('merge', payload);
    } catch (error) {
      feedback = { error: true, text: error.message + '；可重试核对结果，同一次操作不会重复合并。' };
    }
    if (result) {
      feedback = { text: '合并成功，原记录、附件与来源已保留，可以撤销。', result };
      let loaded = false;
      try { loaded = await refresh(); } catch { /* Successful commit remains available to view or undo. */ }
      if (loaded === false) feedback.text = '合并已成功，列表暂未更新；可查看合并记忆或刷新列表。';
      const target = card(result.item.id);
      if (target && document.body.dataset.view === 'library' && loaded !== false) {
        target.scrollIntoView({ block: 'nearest', behavior: 'instant' });
        celebrate(target);
      }
    }
    pending = false; sync();
  }

  function start(source, target) {
    if (source === target || !allowed(source) || !allowed(target)) return;
    const from = item(source), to = item(target);
    void execute({ source_id: source, target_id: target, request_id: crypto.randomUUID(),
      source_updated_at: from.updated_at, target_updated_at: to.updated_at });
  }

  async function undo(identity) {
    if (pending) return;
    pending = true; undoing = true; retry = null; sync();
    try {
      await request(`merge/${encodeURIComponent(identity)}/undo`, {});
      feedback = { text: '已撤销合并，两条原记忆已恢复。' };
      await refresh();
    } catch (error) {
      feedback = { error: true, text: error.message };
    } finally { pending = undoing = false; sync(); }
  }

  notice.addEventListener('click', event => {
    if (event.target.closest('[data-merge-hide-hint]')) { hintDismissed = true; sync(); }
    if (event.target.closest('[data-merge-cancel]')) { sourceId = ''; sync(); }
    if (event.target.closest('[data-merge-dismiss]')) { feedback = retry = null; sync(); }
    if (event.target.closest('[data-merge-retry]') && retry) void execute(retry);
    if (event.target.closest('[data-merge-open]')) window.openMemoryDrawer?.(feedback?.result?.item);
    if (event.target.closest('[data-merge-undo]')) void undo(feedback.result.merge_id);
  });

  // Capture selection before the normal card click can open the detail drawer.
  body.addEventListener('click', event => {
    const node = event.target.closest('.mem-card');
    if (!node) return;
    const button = event.target.closest('[data-memory-merge],[data-memory-undo]');
    if (button) {
      event.preventDefault(); event.stopImmediatePropagation();
      if (button.disabled) return;
      if (button.hasAttribute('data-memory-undo')) { void undo(button.dataset.memoryUndo); return; }
      if (!allowed(node.dataset.id)) return;
      if (sourceId && sourceId !== node.dataset.id) start(sourceId, node.dataset.id);
      else { sourceId = sourceId ? '' : node.dataset.id; feedback = null; sync(); }
    } else if (sourceId && !event.target.closest('button,input,label,a')) {
      event.preventDefault(); event.stopImmediatePropagation(); start(sourceId, node.dataset.id);
    }
  }, true);

  body.addEventListener('dragstart', event => {
    const node = event.target.closest('.mem-card');
    if (!node || !allowed(node.dataset.id) || event.target.closest('input,textarea,a,[data-act=edit],[data-memory-undo]')) { event.preventDefault(); return; }
    sourceId = ''; dragging = node.dataset.id;
    event.dataTransfer.setData('application/x-personal-memory', dragging);
    event.dataTransfer.effectAllowed = 'move';
    node.classList.add('merge-source');
  });
  body.addEventListener('dragover', event => {
    const node = event.target.closest('.mem-card');
    clearTargets();
    if (!dragging || !node || node.dataset.id === dragging || !allowed(node.dataset.id)) return;
    event.preventDefault(); event.dataTransfer.dropEffect = 'move'; node.classList.add('merge-target');
  });
  body.addEventListener('dragleave', event => {
    const node = event.target.closest('.mem-card');
    if (node && !node.contains(event.relatedTarget)) node.classList.remove('merge-target');
  });
  body.addEventListener('drop', event => {
    const target = event.target.closest('.mem-card'), source = dragging;
    clearTargets(); dragging = '';
    if (!source || !target) return;
    event.preventDefault(); start(source, target.dataset.id); sync();
  });
  body.addEventListener('dragend', () => { dragging = ''; clearTargets(); sync(); });
  window.addEventListener('keydown', event => {
    if (event.key === 'Escape' && sourceId) { sourceId = ''; sync(); }
  });
  return { sync, cancelSelection() { sourceId = dragging = ''; clearTargets(); sync(); } };
}

function celebrate(card) {
  card.classList.add('merge-success');
  setTimeout(() => card.classList.remove('merge-success'), 1800);
  if (matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const rect = card.getBoundingClientRect();
  const layer = document.createElement('div'); layer.className = 'memory-merge-burst'; layer.setAttribute('aria-hidden', 'true');
  document.body.append(layer);
  const animations = [];
  for (let i = 0; i < 24; i++) {
    const particle = document.createElement('i');
    const angle = 2 * Math.PI * i / 24, distance = 60 + (i % 4) * 20;
    particle.style.cssText = `left:${rect.left + rect.width / 2}px;top:${rect.top + Math.min(rect.height / 2, 90)}px;background:${['#ff9a28', '#ffca58', '#f291a6', '#a8c99e'][i % 4]};border-radius:${i % 2 ? '50%' : '2px'}`;
    layer.append(particle);
    animations.push(particle.animate([
      { transform: 'translate(-50%,-50%) scale(.4)', opacity: 0 },
      { opacity: 1, offset: .12 },
      { transform: `translate(${Math.cos(angle) * distance}px,${Math.sin(angle) * distance + 28}px) rotate(${i * 47}deg) scale(.2)`, opacity: 0 },
    ], { duration: 650, easing: 'cubic-bezier(.15,.6,.35,1)', fill: 'forwards' }).finished);
  }
  void Promise.allSettled(animations).then(() => layer.remove());
}
