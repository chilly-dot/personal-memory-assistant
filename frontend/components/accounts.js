import { toast, esc } from './ui.js';
import {initSessions} from './account-sessions.js';

export async function initAccountGate() {
  const nativeFetch = window.fetch.bind(window);
  const response = await nativeFetch('/api/auth/session');
  if (!response.ok) throw new Error('无法连接本机账号服务，请升级并启动新版程序');
  const session = await response.json();
  window.pmServerMode = Boolean(session.server_mode);
  window.pmCloudMode = Boolean(session.cloud_mode);
  if(session.cloud_mode){document.title='个人记忆助手 · 云端共享';const hint=document.querySelector('.brand-ver');if(hint){hint.textContent='云端共享工作区';hint.title=location.origin;}}
  if (!session.authenticated) {
    document.body.classList.add('account-locked');
    const gate = document.createElement('main');
    gate.className = 'account-gate';
    gate.innerHTML = `<form class="account-card"><img src="/static/assets/sleepy-cat.png" alt="" onerror="this.hidden=true"><span class="account-eyebrow">PERSONAL MEMORY</span><h1>欢迎回到你的记忆空间</h1><p>在这台设备上，每个账号都有独立的个人资料。</p><label>用户名<input name="username" autocomplete="username" maxlength="32" required placeholder="输入用户名"></label><label>密码<input name="password" type="password" autocomplete="current-password" minlength="6" maxlength="128" required placeholder="至少 6 个字符"></label><p class="account-error" role="alert"></p><button class="account-submit" type="submit">登录</button><button class="account-mode" type="button">还没有账号？立即注册</button><small>账号与数据保存在本机，后续启动会自动登录；换设备请先注册与备份相同的用户名和密码。</small></form>`;
    document.body.append(gate);
    if (session.server_mode) {
      gate.querySelector('h1').textContent=session.cloud_mode?'登录个人记忆助手':'登录局域网记忆助手';
      gate.querySelector('form > p').textContent='使用同一账号，可在不同电脑访问你的个人资料与获准加入的团队。';
      gate.querySelector('small').textContent='数据保存在提供服务的电脑上；登录有效期为 24 小时，退出仅影响当前浏览器。';
      gate.querySelector('[name=password]').minLength=10;
      gate.querySelector('[name=password]').placeholder='至少 10 个字符';
    }
    let register = false;
    const form = gate.querySelector('form'), submit = gate.querySelector('.account-submit'), toggle = gate.querySelector('.account-mode');
    if(session.registration_enabled===false){toggle.hidden=true;gate.querySelector('small').textContent='请使用管理员预先建立的云端账号登录；资料保存在当前服务中。';}
    const otp = document.createElement('label');
    otp.hidden = true;
    otp.innerHTML = '动态码或一次性恢复码<input name="code" autocomplete="one-time-code" maxlength="32" placeholder="验证器中的 6 位数字或恢复码">';
    form.querySelector('.account-error').before(otp);
    toggle.onclick = () => {
      otp.hidden = true;
      form.elements.code.value = '';
      register = !register;
      submit.textContent = register ? '注册并进入' : '登录';
      toggle.textContent = register ? '已有账号？返回登录' : '还没有账号？立即注册';
      form.elements.password.autocomplete = register ? 'new-password' : 'current-password';
      gate.querySelector('.account-error').textContent = '';
    };
    form.onsubmit = async e => {
      e.preventDefault(); submit.disabled = toggle.disabled = true;
      try {
        const r = await nativeFetch(`/api/auth/${register ? 'register' : 'login'}`, { method:'POST', headers:{'content-type':'application/json'}, body:JSON.stringify({username:form.elements.username.value, password:form.elements.password.value, code:form.elements.code.value.trim()}) });
        const data = await r.json();
        if (r.headers.get('X-PM-MFA') === 'required') {
          otp.hidden = false;
          form.elements.code.focus();
        }
        if (!r.ok) throw new Error(data.detail || '登录失败');
        form.elements.password.value = ''; location.reload();
      } catch (err) { gate.querySelector('.account-error').textContent = err.message; }
      finally { submit.disabled = toggle.disabled = false; }
    };
    await new Promise(() => {}); // Application data is not initialized until login.
  }
  const identity = session.account.id;
  const pending = new Map();
  window.pmPendingTasks = () => [...new Set(pending.values())];
  window.pmBeginTask = label => { const key = Symbol(label); pending.set(key, label); return () => pending.delete(key); };
  window.pmAccount = session.account;
  const storage = window.localStorage;
  window.pmStorage = {
    keys: () => Object.keys(storage).filter(key=>key.startsWith(`pm-account:${identity}:`)).map(key=>key.slice(`pm-account:${identity}:`.length)),
    getItem: key => storage.getItem(`pm-account:${identity}:${key}`),
    setItem: (key, value) => storage.setItem(`pm-account:${identity}:${key}`, value),
    removeItem: key => storage.removeItem(`pm-account:${identity}:${key}`),
  };
  window.fetch = async (input, options) => {
    const request = new Request(input instanceof Request ? input : new URL(input, location.href), options);
    if (new URL(request.url).origin === location.origin && new URL(request.url).pathname.startsWith('/api/')) request.headers.set('X-PM-Account', identity);
    const r = await nativeFetch(request);
    if (r.status === 401 && !request.url.includes('/api/auth/')) { document.body.classList.add('account-locked'); location.reload(); }
    return r;
  };
  const tools = document.createElement('details'); tools.className = 'account-tools';
  tools.innerHTML = `<summary aria-label="账号菜单：${esc(session.account.username)}"><img class="account-avatar" src="/static/assets/diet-reference/logo.png" alt=""><span class="account-name">${esc(session.account.username)}</span><span class="account-chevron" aria-hidden="true"></span></summary><div class="account-menu"><button type="button" data-switch>切换账号</button><button type="button" data-logout>退出登录</button></div>`;
  document.querySelector('.status-float').append(tools);
  if(session.server_mode){const b=document.createElement('button');b.type='button';b.dataset.accountSessions='true';b.textContent='账号安全与会话';tools.querySelector('.account-menu').append(b);initSessions(b);}
  document.addEventListener('click',event=>{if(tools.open&&!tools.contains(event.target))tools.open=false;});
  tools.addEventListener('keydown',event=>{if(event.key==='Escape'){tools.open=false;tools.querySelector('summary').focus();}});
  tools.querySelectorAll('[data-switch],[data-logout]').forEach(button => button.onclick = async () => {
    button.disabled = true;
    try {
      const frame = document.querySelector('iframe[src*="resume"]');
      await frame?.contentWindow?.pmFlushAccount?.();
      if (pending.size) throw new Error('请等待任务完成或先取消：' + [...new Set(pending.values())].join('、'));
      const r = await fetch('/api/auth/logout', {method:'POST'});
      if (!r.ok) throw new Error((await r.json()).detail || '暂时无法切换');
      document.body.classList.add('account-locked'); location.reload();
    } catch (err) { toast(err.message, 'err'); button.disabled = false; }
  });
}

export async function initBackupAccounts() {
  const r = await fetch('/api/auth/accounts');
  if (!r.ok) return;
  const {accounts} = await r.json();
  for (const kind of ['export', 'restore']) {
    const box = document.getElementById(`bk-${kind}-accounts`);
    if (!box) continue;
    box.innerHTML = accounts.map(a => `<label class="bk-account-choice"><input type="checkbox" data-account-id="${a.id}" ${a.id === window.pmAccount.id ? 'checked' : ''}>${esc(a.username)}${a.id === window.pmAccount.id ? '（当前账号）' : `<input type="password" data-account-password="${a.id}" autocomplete="off" placeholder="所选账号的密码" disabled>`}</label>`).join('');
    box.addEventListener('change', () => box.querySelectorAll('[data-account-password]').forEach(input => {input.disabled = !box.querySelector(`[data-account-id="${input.dataset.accountPassword}"]`).checked; if(input.disabled) input.value = '';}));
  }
}

export function backupAccounts(kind) {
  const box = document.getElementById(`bk-${kind}-accounts`);
  const account_ids = [...box.querySelectorAll('[data-account-id]:checked')].map(input => input.dataset.accountId);
  if (!account_ids.length) throw new Error('请至少选择一个账号');
  const account_passwords = {};
  for (const id of account_ids) if (id !== window.pmAccount.id) {
    const input = box.querySelector(`[data-account-password="${id}"]`);
    if (!input?.value) throw new Error('请填写其他所选账号的密码');
    account_passwords[id] = input.value;
  }
  return {account_ids, account_passwords};
}
