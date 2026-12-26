import {esc} from './ui.js';
export function sessionRows(rows) {
  return rows.map(s => '<article class="agent-point"><strong>' +
    (s.current ? '当前浏览器' : '其他浏览器会话') + ' · ' + esc(s.device || '未知设备') +
    '</strong><p>登录时间 ' + esc(new Date(s.created_at*1000).toLocaleString()) +
    '<br>到期时间 ' + esc(new Date(s.expires_at*1000).toLocaleString()) +
    '</p><button type="button" class="sb-btn" data-session-revoke="' + esc(s.id) + '">' +
    (s.current ? '退出当前会话' : '撤销该会话') + '</button></article>').join('') || '<p>没有可用会话，请重新登录。</p>';
}
export function securityAlert(events, seen) {
  return events.some(item => item.id > seen && /失败|恢复码|关闭双因素|登录成功|批准手机接入|下载备份|导出备份/.test(item.event));
}

export function initSessions(opener) {
  const dialog = document.createElement('dialog');
  dialog.className = 'agent-tool-dialog pm-security';
  dialog.setAttribute('aria-labelledby','session-title');
  dialog.innerHTML = `<header class="agent-section-heading">
    <h2 id="session-title">账号安全与会话</h2><button type="button" class="sb-btn" data-close>关闭</button></header>
    <p data-session-status role="status"></p>
    <section hidden data-factor><h3>双因素验证</h3>
    <form><p data-state></p><label>当前密码<input type="password" autocomplete="current-password" required maxlength="128" name="password"></label>
    <div data-secret hidden>在验证器中手动添加以下密钥，选择基于时间的 6 位动态码。绑定限时 10 分钟，请勿分享密钥。<pre></pre></div>
    <label hidden data-code>动态码或一次性恢复码<input name="code" maxlength="32" autocomplete="one-time-code"></label>
    <button class="sb-btn" type="submit"></button></form>
    <div data-recovery hidden><strong>请离线保存以下一次性恢复码，关闭后无法再次查看。</strong><pre></pre></div></section>
    <h3>浏览器会话</h3><p>撤销后需重新登录。已配对的手机请在设备管理中单独撤销。</p>
    <div data-session-list></div><h3>近期安全记录</h3><p>如果看到陌生登录，请立即撤销对应会话并检查账号安全。</p><ol></ol>`;
  document.body.append(dialog);
  const get = selector => dialog.querySelector(selector);
  const form = get('form'), status = get('[role=status]'), submit = get('[type=submit]');
  const menu = opener.closest('details');
  let generation = 0;
  async function api(path, options) {
    const r = await fetch('/api/auth/' + path, options);
    const data = await r.json();
    if (!r.ok) throw new Error(data.detail || '操作失败，请稍后重试');
    return data;
  }
  function step(action) {
    form.dataset.action = action;
    get('[data-secret]').hidden = action !== 'enable';
    get('[data-code]').hidden = action === 'setup';
    form.elements.code.required = action !== 'setup';
    submit.textContent = {setup:'绑定验证器',enable:'验证并开启',disable:'关闭双因素验证'}[action];
  }
  async function load() {
    const ticket = ++generation;
    const data = await api('sessions');
    if (ticket !== generation) return;
    get('[data-session-list]').innerHTML = sessionRows(data.sessions);
    get('ol').innerHTML = data.events.map(e => '<li>' + esc(new Date(e.time*1000).toLocaleString()) +
      ' · ' + esc(e.event) + ' ' + esc(e.device || '') + '</li>').join('');
    window.pmStorage.setItem('security-seen', String(data.events[0]?.id || 0));
    menu.removeAttribute('data-alert');
    get('[data-factor]').hidden = !data.cloud_mode;
    get('[data-state]').textContent = (data.mfa_enabled ? '已开启，剩余 ' + data.recovery_remaining +
      ' 个恢复码。' : '未开启。') + '更改后其他浏览器会话将退出。';
    step(data.mfa_enabled ? 'disable' : 'setup');
  }
  async function check() {
    if (document.hidden || dialog.open) return;
    try {
      const data = await api('sessions');
      if (dialog.open) return;
      const seen = Number(window.pmStorage.getItem('security-seen') || 0);
      const current = data.sessions.find(s => s.current);
      const relevant = data.events.filter(e => !(/登录成功/.test(e.event) && current &&
        current.device === e.device && Math.abs(e.time - current.created_at) < 0.05));
      menu.toggleAttribute('data-alert', securityAlert(relevant, seen));
    } catch { /* The dialog reports network errors on demand. */ }
  }
  check();
  setInterval(check, 60000);
  opener.onclick = async () => {
    dialog.showModal();
    get('[data-session-list]').textContent = '正在读取…';
    status.textContent = '';
    try { await load(); } catch(e) { status.textContent = e.message; }
  };
  get('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('cancel', event => { if (submit.disabled) event.preventDefault(); });
  dialog.addEventListener('close', () => {
    generation++;
    form.reset();
    get('[data-factor]').hidden = get('[data-recovery]').hidden = true;
    dialog.querySelectorAll('pre,ol,[data-session-list]').forEach(el => el.textContent = '');
    opener.focus();
  });
  form.onsubmit = async event => {
    event.preventDefault();
    const action = form.dataset.action;
    submit.disabled = get('[data-close]').disabled = true;
    status.textContent = '';
    try {
      const data = await api('factor', {method:'POST', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({action, password:form.elements.password.value, code:form.elements.code.value.trim()})});
      if (action === 'setup') {
        get('[data-secret] pre').textContent = data.secret;
        step('enable');
        form.elements.code.focus();
      } else {
        form.reset();
        get('[data-secret] pre').textContent = '';
        get('[data-secret]').hidden = true;
        get('[data-recovery] pre').textContent = data.recovery_codes.join('\n');
        get('[data-recovery]').hidden = !data.recovery_codes.length;
        status.textContent = action === 'enable' ? '双因素验证已开启，请保存恢复码。' : '双因素验证已关闭。';
        await load();
      }
    } catch(e) { status.textContent = e.message; }
    finally { submit.disabled = get('[data-close]').disabled = false; }
  };
  dialog.addEventListener('click', async event => {
    const b = event.target.closest('[data-session-revoke]');
    if (!b) return;
    b.disabled = true;
    try {
      const data = await api('sessions/' + encodeURIComponent(b.dataset.sessionRevoke), {method:'DELETE'});
      if (data.current_revoked) { location.reload(); return; }
      status.textContent = '已撤销，其他会话不受影响。';
      get('[data-session-list]').innerHTML = sessionRows((await api('sessions')).sessions);
    } catch(e) { status.textContent = e.message; }
    finally { b.disabled = false; }
  });
}
