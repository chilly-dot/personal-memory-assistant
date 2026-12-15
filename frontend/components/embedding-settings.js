export function localPreparationSummary(status){
  if(!status)return '尚未取得本地模型状态，请重新检查；这不影响关键词检索。';
  return status.ready?'文件和运行依赖已准备。可点击“测试本地模型”确认能否加载并推理。':'本地模型文件或运行依赖尚未准备；当前可使用关键词检索。选择本地方式不会自动安装或下载模型。';
}
export function initEmbeddingSettings(){
  const form=document.getElementById('settings-form'),select=form?.elements.embed_provider;
  if(!select)return async()=>{};
  const remote=document.getElementById('embed-remote-fields'),local=document.getElementById('embed-local-info'),status=document.getElementById('embed-local-status'),test=document.getElementById('test_embed'),refresh=document.getElementById('embed-local-refresh');
  let generation=0;
  async function render(){
    const ticket=++generation,isLocal=select.value==='local-e5';remote.hidden=isLocal;local.hidden=!isLocal;
    document.getElementById('embed-mode-note').textContent=isLocal?'使用本机 E5 模型；下方无需填写远程服务凭据。保存设置后生效。':'把待检索文字发送到你配置的语义服务，可能产生接口费用。保存设置后生效。';
    if(!test.disabled)test.textContent=isLocal?'测试本地模型':'测试远程接口';
    if(!isLocal)return;
    status.textContent='正在检查本地模型文件与依赖…';refresh.disabled=true;
    try{
      const response=await fetch('/api/settings/local-embedding');if(!response.ok)throw Error('无法读取本地模型状态，请确认新版后台已重启后重试。');
      const data=await response.json();if(ticket===generation)status.textContent=localPreparationSummary(data);
    }catch(error){if(ticket===generation)status.textContent=error.message;}
    finally{if(ticket===generation)refresh.disabled=false;}
  }
  select.addEventListener('change',render);refresh.addEventListener('click',render);void render();return render;
}
