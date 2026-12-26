"""Exercise updated resume dependencies in a real browser using synthetic data."""
import argparse
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request
import uuid

import fitz

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/cloud-resume-security'

SMOKE = r'''
import { registerIcons } from '../src/registerIcons';
import { exportElementToPdf } from '../src/utils/exportPdf';
const state = window as any;
const rawIcons = import.meta.glob<string>('../src/assets/icons/*.svg', { eager:true, query:'?raw', import:'default' });
// Compare DOM geometry/attributes, not XML-vs-HTML serialization of empty tags.
function canonical(node: Node): any {
  if (node.nodeType !== Node.ELEMENT_NODE) return [node.nodeType,node.nodeValue];
  const element = node as Element;
  return [element.namespaceURI,element.localName,Array.from(element.attributes).map(a=>[a.name,a.value]).sort(),Array.from(element.childNodes).map(canonical)];
}
state.__securityDone = false;
try {
  registerIcons(); registerIcons();
  const expected = Object.keys(rawIcons).length;
  let vectorsMatch = true;
  const rendered = [];
  for (const [file, raw] of Object.entries(rawIcons)) {
    const id = 'icon-' + file.slice(file.lastIndexOf('/') + 1, -4);
    const symbol = document.getElementById(id)!;
    const original = new DOMParser().parseFromString(raw, 'image/svg+xml').documentElement;
    vectorsMatch &&= !!symbol && JSON.stringify(Array.from(symbol.childNodes).map(canonical)) === JSON.stringify(Array.from(original.childNodes).map(canonical)) && symbol.getAttribute('viewBox') === original.getAttribute('viewBox');
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('width', '32'); svg.setAttribute('height', '32');
    const use = document.createElementNS(svg.namespaceURI, 'use');
    use.setAttribute('href', '#' + id); svg.appendChild(use);
    document.querySelector('#icons')!.appendChild(svg); rendered.push(use);
  }
  await new Promise<void>(resolve => requestAnimationFrame(() => resolve()));
  const allRendered = rendered.every(use => { const b = use.getBBox(); return b.width > 0 && b.height > 0; });
  const mount = document.querySelector<HTMLElement>('#resume')!;
  for (let i=0; i<65; i++) { const p=document.createElement('p'); p.textContent='Synthetic resume test '+i+' — 仅合成数据，不调用模型。'; mount.appendChild(p); }
  let blob: Blob | undefined;
  const originalURL = URL.createObjectURL.bind(URL);
  URL.createObjectURL = (value: Blob | MediaSource) => { if (value instanceof Blob) blob = value; return originalURL(value); };
  const originalClick = HTMLAnchorElement.prototype.click;
  HTMLAnchorElement.prototype.click = function() { if (!this.href.startsWith('blob:')) originalClick.call(this); };
  await exportElementToPdf(mount, {name:'Synthetic',position:'Test',phone:'00000000000'}, 'synthetic-security.pdf');
  for(let i=0; i<30 && !blob; i++) await new Promise(resolve => setTimeout(resolve,100));
  if (!blob) throw new Error('PDF export did not produce a Blob');
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary=''; for(let i=0;i<bytes.length;i+=32768) binary+=String.fromCharCode(...bytes.subarray(i,i+32768));
  state.__securityPdf = btoa(binary);
  state.__securityResults = {expectedIcons:expected,icons:document.querySelectorAll('#__svg__icons__dom__ symbol').length,
    registryCount:document.querySelectorAll('#__svg__icons__dom__').length,vectorsMatch,allRendered,
    pdfPages:state.__resumePdfMeta.pages,pdfBytes:bytes.length,pdfHeader:new TextDecoder().decode(bytes.subarray(0,5))};
} catch(error) { state.__securityError=String(error); }
state.__securityDone=true;
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--app', type=Path, default=ROOT / 'resume-app')
    app = parser.parse_args().app.resolve()
    assert app.is_relative_to(ROOT.resolve())
    OUT.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:8]
    html = app / 'tests' / ('cloud-security-' + token + '.html')
    script = html.with_suffix('.ts')
    assert not html.exists() and not script.exists()
    html.parent.mkdir(parents=True, exist_ok=True)
    html.write_text('<!doctype html><meta charset="utf-8"><title>Synthetic resume verification</title>'
                    '<style>#icons{display:flex;gap:20px}#resume{width:794px;min-height:2400px;background:white;font:16px/1.7 Arial}p{margin:0 0 14px}</style>'
                    '<h1>Synthetic verification</h1><div id="icons"></div><div id="resume"></div>'
                    '<script type="module" src="./' + script.name + '"></script>', encoding='utf-8')
    script.write_text(SMOKE, encoding='utf-8')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    host = f'http://127.0.0.1:{port}'
    prefix = [str(ROOT / 'qa/node_modules/agent-browser/bin/agent-browser-win32-x64.exe'),
              '--session', 'resume-security-' + token, '--executable-path',
              os.environ.get('PM_TEST_CHROME', r'C:\Users\HP\.agent-browser\browsers\chrome-158.0.8127.107\chrome.exe'), '--json']

    def browser(*args):
        # A detached browser daemon may retain inherited pipe handles on Windows.
        # Redirect to files so communicate() cannot wait forever for pipe EOF.
        with (OUT / 'browser-out.json').open('w', encoding='utf-8') as output, (OUT / 'browser-error.txt').open('w', encoding='utf-8') as error:
            subprocess.run([*prefix, *args], stdout=output, stderr=error, timeout=60)
        value = json.loads((OUT / 'browser-out.json').read_text('utf-8-sig'))
        if not value.get('success'):
            raise RuntimeError(value.get('error'))
        return value['data']

    server = None
    try:
        with (OUT / 'vite.log').open('w', encoding='utf-8') as log:
            server = subprocess.Popen(['node', str(app / 'node_modules/vite/bin/vite.js'), '--host', '127.0.0.1',
                                       '--port', str(port), '--strictPort'], cwd=app, stdout=log, stderr=log,
                                      creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            deadline = time.monotonic() + 40
            while True:
                try:
                    urllib.request.urlopen(host + '/resume/', timeout=1).close()
                    break
                except Exception:
                    if time.monotonic() > deadline or server.poll() is not None:
                        raise RuntimeError('Synthetic Vite server unavailable')
                    time.sleep(.1)
            browser('set', 'viewport', '1440', '960')
            page_url = host + '/resume/tests/' + html.name + '?run=' + token
            browser('open', page_url)
            browser('wait', '--fn', 'location.href === ' + json.dumps(page_url) + ' && window.__securityDone === true')
            error = browser('eval', 'window.__securityError || null').get('result')
            assert not error, error
            data = browser('eval', 'window.__securityResults').get('result')
            assert data['expectedIcons'] == data['icons'] == 8 and data['registryCount'] == 1, data
            assert data['vectorsMatch'] and data['allRendered'], data
            assert data['pdfHeader'] == '%PDF-' and data['pdfPages'] >= 2 and data['pdfBytes'] > 1000, data
            payload = base64.b64decode(browser('eval', 'window.__securityPdf').get('result'), validate=True)
            (OUT / 'synthetic-security.pdf').write_bytes(payload)
            with fitz.open(stream=payload, filetype='pdf') as document:
                assert document.page_count == data['pdfPages']
                assert all(len(page.get_images()) >= 1 and abs(page.rect.width - 595.28) < 1 for page in document)
            browser('screenshot', str(OUT / 'icons-and-resume.png'))
            data.update({'ok': True, 'real_chrome': True, 'pdf_parser_verified': True,
                         'synthetic_data_only': True, 'paid_model_calls': 0})
            (OUT / 'results.json').write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(data, ensure_ascii=False))
    finally:
        try:
            browser('close')
        except Exception:
            pass
        if server is not None:
            server.terminate()
            server.wait(timeout=15)
        html.unlink(missing_ok=True)
        script.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
