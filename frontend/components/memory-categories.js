import { esc, toast, loadCategories, CATEGORIES, CATEGORY_META } from './ui.js';

export function initCategories() {
  const dialog = document.getElementById('category-dialog');
  const list = document.getElementById('category-list');
  let busy = false;
  const render = () => {
    list.innerHTML = CATEGORIES.map(id => {
      const row = CATEGORY_META[id];
      return `<form class="category-row" data-category-id="${esc(id)}"><span aria-hidden="true">${esc(row.icon)}</span><input aria-label="分类名称" maxlength="50" value="${esc(row.zh)}" required ${row.fixed ? 'readonly' : ''}>${row.fixed ? '<small>固定入口</small>' : '<button class="sb-btn" type="submit">保存名称</button><button class="sb-btn danger" type="button" data-category-delete>删除</button>'}</form>`;
    }).join('');
  };
  async function mutate(url, method, body) {
    if (busy) return;
    busy = true;
    dialog.querySelectorAll('button').forEach(b => b.disabled = true);
    try {
      const response = await fetch(url, { method, headers: { 'content-type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body) });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : '分类操作失败');
      await loadCategories(); render();
      window.dispatchEvent(new Event('memory-categories-changed'));
      toast(method === 'DELETE' ? `分类已删除，${result.moved} 条记忆已移入未分类` : '分类已保存', 'ok');
      return true;
    } catch (error) { toast(error.message, 'err'); return false; }
    finally { busy = false; dialog.querySelectorAll('button').forEach(b => b.disabled = false); }
  }
  document.getElementById('lib-manage-categories').addEventListener('click', async () => {
    try { await loadCategories(); render(); dialog.showModal(); }
    catch (error) { toast(error.message, 'err'); }
  });
  document.getElementById('category-close').onclick = () => { if (!busy) dialog.close(); };
  dialog.addEventListener('cancel', e => { if (busy) e.preventDefault(); });
  document.getElementById('category-create').addEventListener('submit', async e => {
    e.preventDefault();
    if (await mutate('/api/memory/categories', 'POST', { name: document.getElementById('category-new-name').value.trim() })) e.target.reset();
  });
  list.addEventListener('submit', async e => {
    e.preventDefault();
    await mutate('/api/memory/categories/' + encodeURIComponent(e.target.dataset.categoryId), 'PUT', { name: e.target.querySelector('input').value.trim() });
  });
  list.addEventListener('click', async e => {
    if (!e.target.closest('[data-category-delete]') || busy) return;
    const row = e.target.closest('[data-category-id]');
    if (!window.confirm(`删除“${CATEGORY_META[row.dataset.categoryId].zh}”分类？其中的记忆将移入“未分类”，记忆内容和附件都会保留。`)) return;
    await mutate('/api/memory/categories/' + encodeURIComponent(row.dataset.categoryId), 'DELETE');
  });
}
