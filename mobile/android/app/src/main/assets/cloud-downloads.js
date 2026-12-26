(() => {
  window.__pmDownloadCleanup?.();
  const cleanups = [];
  window.__pmDownloadCleanup = () => { for (const clean of cleanups.splice(0)) clean(); };
  const receive = event => {
    if (event.data !== 'pm-download-port' || !event.ports[0] || (event.source && event.source !== window)) return;
    window.removeEventListener('message',receive);
    const port = event.ports[0], seen = new WeakSet();
    cleanups.push(() => port.close());
    let busy = false;
    async function save(anchor) {
      if (busy) return;
      busy = true;
      try {
        const blob = await (await fetch(anchor.href)).blob();
        if (blob.size > 20 * 1024 * 1024) throw Error('size');
        port.postMessage(JSON.stringify({type:'start', size:blob.size, name:anchor.download || 'export', mime:blob.type || 'application/octet-stream'}));
        let sequence = 0;
        for (let start = 0; start < blob.size; start += 49152) {
          const bytes = new Uint8Array(await blob.slice(start,start+49152).arrayBuffer());
          let text = ''; for (const byte of bytes) text += String.fromCharCode(byte);
          port.postMessage(JSON.stringify({type:'chunk',sequence:sequence++,data:btoa(text)}));
        }
        port.postMessage(JSON.stringify({type:'finish'}));
      } catch {
        port.postMessage(JSON.stringify({type:'abort'}));
        alert('导出失败或文件超过20MB，请重试或在PC端导出。');
      } finally { busy = false; }
    }
    function install(doc) {
      if (!doc || seen.has(doc)) return;
      seen.add(doc);
      const isBlob = a => a?.hasAttribute('download') && a.href.startsWith('blob:');
      const click = event => {
        const a = event.target.closest?.('a[download]');
        if (!isBlob(a)) return;
        event.preventDefault();event.stopImmediatePropagation();void save(a);
      };
      doc.addEventListener('click',click,true);
      cleanups.push(() => doc.removeEventListener('click',click,true));
      // PDF/resume exporters also call click() on detached anchors.
      const proto = doc.defaultView.HTMLAnchorElement.prototype, original = proto.click;
      function patched() { if (isBlob(this)) void save(this); else return original.call(this); }
      proto.click = patched;
      cleanups.push(() => { if (proto.click === patched) proto.click = original; });
      const frames = () => {
        for (const frame of doc.querySelectorAll('iframe')) {
          try { install(frame.contentDocument); } catch { /* Other origins receive no port. */ }
          if (!frame.dataset.pmDownloadObserved) {
            frame.dataset.pmDownloadObserved = '1';
            const loaded = () => { try { install(frame.contentDocument); } catch {} };
            frame.addEventListener('load',loaded);
            cleanups.push(() => { frame.removeEventListener('load',loaded); delete frame.dataset.pmDownloadObserved; });
          }
        }
      };
      const observer = new MutationObserver(frames);observer.observe(doc,{childList:true,subtree:true});
      cleanups.push(() => observer.disconnect());frames();
    }
    install(document);
  };
  window.addEventListener('message',receive);
  cleanups.push(() => window.removeEventListener('message',receive));
  return true;
})();
