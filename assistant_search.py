"""Isolated Google search element. No session data, ERP assets or query in this document."""
import secrets

from assistant_chat import google_engine


def send_search_frame(handler):
    engine = google_engine()
    if not engine:
        handler.send_error(404)
        return
    nonce = secrets.token_hex(16)
    html = """<!doctype html><html lang="vi"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Kết quả Google</title>
<style>body{font:15px/1.5 system-ui,sans-serif;color:#184559;margin:0;overflow-wrap:anywhere}
#status{padding:1rem;background:#f3f9f9;border-radius:10px}.gsc-control-cse{padding:0!important}</style>
<p role="status" id="status">Đang kết nối Google…</p><div id="results"></div>
<script nonce="NONCE">
const notice = document.querySelector('#status');
const failed = () => { notice.textContent = 'Chưa nhận được kết quả từ Google. Hãy thử lại sau hoặc chọn Hỏi ERP.'; };
const timeout = setTimeout(failed, 15000);
window.addEventListener('message', event => {
  if (event.source !== parent || event.origin !== location.origin || parent === window) return;
  const query = event.data?.query;
  if (typeof query !== 'string' || !query.trim() || query.length > 1200) return;
  window.__gcse = {
    parsetags: 'explicit',
    initializationCallback() {
      const api = google.search.cse.element;
      api.render({div: 'results', tag: 'searchresults-only', gname: 'public',
        attributes: {autoSearchOnLoad: false, enableHistory: false}});
      api.getElement('public').execute(query);
    },
    searchCallbacks: {web: {rendered() {
      clearTimeout(timeout);
      notice.hidden = true;
    }}}
  };
  const script = document.createElement('script');
  script.src = 'https://cse.google.com/cse.js?cx=ENGINE';
  script.onerror = failed;
  document.head.append(script);
}, {once:true});
if (parent !== window) parent.postMessage('lg-search-ready', location.origin);
</script></html>""".replace('NONCE', nonce).replace('ENGINE', engine)
    payload = html.encode('utf-8')
    google = 'https://cse.google.com https://www.google.com https://www.gstatic.com'
    policy = (f"sandbox allow-scripts allow-popups; default-src 'none'; script-src 'nonce-{nonce}' {google}; "
              f"style-src 'unsafe-inline' {google}; connect-src {google}; img-src https: data:; "
              f"frame-src {google}; base-uri 'none'; frame-ancestors 'self'; form-action 'none'")
    handler.send_response(200)
    handler.send_header('Content-Type', 'text/html; charset=utf-8')
    handler.send_header('Content-Length', str(len(payload)))
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('Content-Security-Policy', policy)
    handler.send_header('Referrer-Policy', 'no-referrer')
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.end_headers()
    handler.wfile.write(payload)
