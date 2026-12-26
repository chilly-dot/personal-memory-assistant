import {initDataCenter} from './data-center.js';
// Device permissions never reuse the account password or model credentials.
export function initDevices() {
  const root = document.getElementById('device-settings');
  if (!root || root.dataset.ready) return;
  root.dataset.ready = '1';
  const status = root.querySelector('[data-device-status]');
  const list = root.querySelector('[data-device-list]');
  const code = root.querySelector('[data-device-code]');
  let invitation = null;
  const api = async (path, options = {}) => {
    const response = await fetch('/api/devices' + path, options);
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '设备操作失败');
    return data;
  };
  const refreshCenter=initDataCenter(root,api);
  const act = async (button, fn) => {
    button.disabled = true;
    try { await fn(); } catch (error) { status.textContent = error.message; }
    finally { button.disabled = false; refreshCenter?.(); }
  };
  async function refresh() {
    const data = await api('');
    list.replaceChildren();
    for (const device of data.devices) {
      const row = document.createElement('article'); row.className = 'device-row';
      const name = document.createElement('strong'); name.textContent = device.name;
      const info = document.createElement('p');
      const expired = device.expires * 1000 <= Date.now();
      info.textContent = `${device.state === 'revoked' ? '已撤销' : expired ? '已过期' : ({pending:'等待核对',approved:device.workspace?'已授权资料同步':'已授权待办同步'}[device.state] || '未知状态')} · 范围：${device.workspace?'待办、记忆、饮食草稿、体重、提醒和所选通知':'待办读写'} · 最近连接：${device.last_seen ? new Date(device.last_seen * 1000).toLocaleString() : '暂无'}`;
      row.append(name, info);
      if (device.state === 'pending' && !expired) {
        const label = document.createElement('label'); label.textContent = '输入手机上显示的6位验证码 ';
        const input = document.createElement('input'); input.inputMode = 'numeric'; input.maxLength = 6;
        input.placeholder = '核对手机后填写'; input.autocomplete = 'off';
        label.append(input);
        const button = document.createElement('button'); button.type = 'button'; button.className = 'sb-btn primary'; button.textContent = '批准这台设备';
        button.addEventListener('click', () => act(button, async () => {
          if (!/^\d{6}$/.test(input.value)) throw new Error('请填写手机显示的6位验证码');
          await api(`/${device.id}/approve`, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({verification:input.value})});
          status.textContent = device.workspace?'已按显示范围授权当前账号资料同步，不包含模型密钥或终端执行。':'设备已授权，仅能读取和修改当前账号的待办。'; await refresh();
        }));
        row.append(label, button);
      }
      if (device.state !== 'revoked') {
        const button = document.createElement('button'); button.type = 'button'; button.className = 'sb-btn'; button.textContent = '撤销设备';
        button.addEventListener('click', () => act(button, async () => {
          await api(`/${device.id}`, {method:'DELETE'});
          status.textContent = '已撤销。手机下次连接将被拒绝，手机上的离线副本需在手机上清除。'; await refresh();
        }));
        row.append(button);
      }
      list.append(row);
    }
    if (!data.devices.length) list.textContent = '还没有配对设备。生成配对码后，在安卓端填写本服务的 HTTPS 地址和配对码。';
  }
  root.querySelector('[data-device-invite]').addEventListener('click', event => act(event.currentTarget, async () => {
    invitation = await api('/invitations', {method:'POST'});
    code.textContent = invitation.code; code.hidden = false;
    status.textContent = '配对码5分钟有效，只能使用一次；请仅交给你自己的设备。手机申请后，刷新列表并核对验证码。';
  }));
  root.querySelector('[data-device-refresh]').addEventListener('click', event => act(event.currentTarget, refresh));
  root.querySelector('[data-device-workspace-invite]')?.addEventListener('click',event=>act(event.currentTarget,async()=>{
    invitation=await api('/workspace-invitations',{method:'POST'});code.textContent=invitation.code;code.hidden=false;
    status.textContent='资料共享配对码5分钟有效；批准时请核对设备名称、验证码和资料范围。';
  }));
  document.querySelector('[data-sblock="devices"]')?.addEventListener('click', () => refresh().catch(e => { status.textContent = e.message; }));
  // Codes are not stored in localStorage or diagnostic logs.
  setInterval(() => {
    if (invitation && Date.now() >= invitation.expires_at * 1000) {
      code.textContent = ''; code.hidden = true; invitation = null;
      status.textContent = '配对码已过期；已提交的设备申请仍可在10分钟内核对。';
    }
  }, 1000);
}
