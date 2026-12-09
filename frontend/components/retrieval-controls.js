// Index readiness is distinct from provider connectivity or semantic answer quality.
const count = value => Number.isSafeInteger(value) && value >= 0 ? value : 0;

export function retrievalSummary(status) {
  if (status.provider === 'local-e5') {
    if (!status.local?.ready) return '本地模型尚未就绪，当前使用关键词检索。请先按本地模型说明完成准备。';
    return `本地CPU检索（实验） · 索引已覆盖 ${count(status.indexed)}/${count(status.total)} 条，待补建 ${count(status.pending)} 条；首次使用会加载模型，编码不调用付费API。相近候选仍需核对原文，可能漏检。`;
  }
  if (!status.configured) return '当前使用关键词检索。配置并保存 Embedding 模型后可补建语义索引。';
  return `当前模型的语义索引已覆盖 ${count(status.indexed)}/${count(status.total)} 条记忆，待补建 ${count(status.pending)} 条。接口失败时仍使用关键词；索引就绪不代表接口已联通。`;
}

export function initRetrievalControls() {
  const button = document.getElementById('reindex-memory');
  const output = document.getElementById('retrieval-status');
  if (!button || !output) return async () => {};
  let busy = false;
  let generation = 0;
  let lastStatus = {};
  const render = status => {
    lastStatus = status;
    output.textContent = retrievalSummary(status);
    button.disabled = busy || !status.configured || !count(status.pending);
  };
  const refresh = async () => {
    const current = ++generation;
    try {
      const response = await fetch('/api/memory/retrieval-status');
      if (!response.ok) throw new Error('暂时无法读取语义索引状态');
      const status = await response.json();
      if (current === generation) render(status);
    } catch (error) {
      if (current === generation) { output.textContent = error.message; button.disabled = true; }
    }
  };
  button.onclick = async () => {
    if (busy || button.disabled) return;
    if (window.pmHasUnsaved?.(document.getElementById('settings-form'))) {
      output.textContent = '请先保存模型设置，再补建索引。'; return;
    }
    const confirmation = lastStatus.provider === 'local-e5'
      ? '本批最多在本机处理10条个人记忆，首次使用会加载本地CPU模型，不调用付费Embedding API。继续补建？'
      : '本批最多发送10条个人记忆正文到已保存的 Embedding 服务，可能产生费用。继续补建？';
    if (!window.confirm(confirmation)) return;
    busy = true; button.disabled = true;
    const current = ++generation;
    output.textContent = '正在补建本批语义索引，原记忆与附件保持可用…';
    try {
      const response = await fetch('/api/memory/reindex', {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({limit: 10})});
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : '本批索引补建未完成');
      if (current !== generation) return;
      render(result.status);
      const stopped = result.stopped === 'configuration_changed' ? '模型设置已变化，本批停止。'
        : result.stopped ? (result.status?.provider === 'local-e5' ? '本地模型暂不可用或输入过长，本批停止，请检查模型准备情况。' : '接口不可用或预算不足，本批停止，请检查配置和用量。') : '';
      output.textContent = `本批已补建 ${count(result.completed)} 条，跳过已变化记录 ${count(result.skipped)} 条。${stopped} ${retrievalSummary(result.status)}`;
    } catch (error) {
      if (current === generation) output.textContent = error.message;
    } finally {
      busy = false;
      if (current === generation) button.disabled = !lastStatus.configured || !count(lastStatus.pending);
      else await refresh();
    }
  };
  return refresh;
}
