"""Browser harness for environments where HTTP navigation is unavailable.

The same compiled application runs in Chromium; fetch goes to the real ASGI
app through TestClient. This does not exercise HTTP transport or CSP delivery.
"""
from __future__ import annotations

import base64
import json
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]


def bundle_for_browser() -> str:
    frontend = ROOT / 'frontend'
    with TemporaryDirectory(prefix='noesis-offline-') as tmp:
        subprocess.run(['node', str(frontend / 'node_modules/typescript/bin/tsc'), '-p', str(frontend / 'tsconfig.json'),
                        '--module', 'commonjs', '--moduleResolution', 'node', '--noEmit', 'false',
                        '--rootDir', str(frontend / 'src'), '--outDir', tmp], check=True)
        root = Path(tmp)
        factories = []
        for path in sorted(root.rglob('*.js')):
            name = json.dumps(path.relative_to(root).as_posix())
            factories.append(f'{name}: function(require,module,exports){{\n{path.read_text()}\n}}')
    return '''(function(){
const modules = {''' + ',\n'.join(factories) + '''};
const cache = Object.create(null);
function load(id){
  if(cache[id]) return cache[id].exports;
  const m={exports:{}}; cache[id]=m;
  modules[id](relative=>{
    const parts=id.split('/'); parts.pop();
    for(const p of relative.split('/')){if(p==='..')parts.pop();else if(p!=='.')parts.push(p);}
    return load(parts.join('/'));
  },m,m.exports);
  return m.exports;
}
load('main.js');
})();'''


def mount(page, client, bundle):
    css = (ROOT / 'frontend/styles/app.css').read_text()
    def font(match):
        data = (ROOT / 'frontend/public/fonts' / match[1]).read_bytes()
        return 'url(data:font/woff;base64,' + base64.b64encode(data).decode() + ')'
    css = re.sub(r"url\('\./fonts/([^']+)'\)", font, css)
    page.set_content(f'<!doctype html><html><head><style>{css}</style></head><body><div id="app"></div></body></html>')
    def request(_source, path, init):
        response = client.request(init.get('method') or 'GET', path, content=init.get('body'), headers=init.get('headers') or {})
        return {'body': response.text, 'status': response.status_code, 'headers': dict(response.headers)}
    page.expose_binding('noesisRequest', request)
    page.evaluate('''() => { window.fetch = async (path, init={}) => {
      if(init.signal?.aborted) throw new DOMException('Aborted','AbortError');
      const out=await window.noesisRequest(String(path),{method:init.method,body:init.body,headers:init.headers});
      if(init.signal?.aborted) throw new DOMException('Aborted','AbortError');
      return new Response(out.body,{status:out.status,headers:out.headers});
    }; }''')
    page.add_script_tag(content=bundle)
