#!/usr/bin/env python3
"""個人賽與團體賽共用伺服器；各賽事路由獨立。"""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json, os, re, sys, threading, webbrowser
from individual_backend import fetch_api, online_count
from coach_backend import handle as coach_handle
from discover_backend import discover_payload
import live_generic
from elementary_backend import live_payload as elementary_live, streams_payload as elementary_streams, start_poller as elementary_poller

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get('PORT', '8765'))
FILES = {'/': 'live.html', '/index.html': 'live.html',
         '/individual/': 'individual.html', '/individual/index.html': 'individual.html',
         '/team/': 'team.html', '/team/index.html': 'team.html',
         '/team/hero-hualien-2026.png': 'hero-hualien-2026.png', '/elementary/': 'elementary.html', '/elementary/index.html': 'elementary.html', '/elementary/hero-elementary-cup.png': 'hero-elementary-cup.png', '/team/data.json': 'data.json', '/team/team-progress.json': 'team-progress.json'}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def reply(self, status, data, kind='application/json; charset=utf-8'):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        self.wfile.write(data)
    def do_GET(self):
        path = self.path.split('?')[0]
        if coach_handle(self,path,'GET'): return
        if path == '/elementary/live':
            try: self.reply(200, elementary_live())
            except Exception:
                self.reply(502, json.dumps({'error':'國小盃官方即時資料暫時無法取得，請稍後重試。'},ensure_ascii=False).encode())
            return
        if path == '/elementary/streams':
            try: self.reply(200, elementary_streams())
            except Exception:
                self.reply(502, json.dumps({'error':'國小盃直播連結暫時無法取得，請稍後重試。'},ensure_ascii=False).encode())
            return
        if path in ('/individual', '/team', '/elementary'):
            self.send_response(302); self.send_header('Location', path+'/'); self.end_headers(); return
        if path == '/live/ready':
            try: self.reply(200, json.dumps(live_generic.ready_map()).encode())
            except Exception: self.reply(200, b'{}')
            return
        ml = re.fullmatch(r'/live/(\d{3,9})(/|/data|/streams)?', path)
        if ml:
            oid, sub = ml.group(1), ml.group(2)
            if sub is None: self.send_response(302); self.send_header('Location', path+'/'); self.end_headers(); return
            if oid not in live_generic.known_ids(): self.send_error(404); return
            if sub == '/': self.reply(200, (ROOT/'live.html').read_bytes(), 'text/html; charset=utf-8'); return
            try: self.reply(200, live_generic.payload(oid) if sub == '/data' else live_generic.streams(oid))
            except Exception: self.reply(502, json.dumps({'error':'暫時無法取得'},ensure_ascii=False).encode())
            return
        if path == '/discover':
            try: self.reply(200, discover_payload())
            except Exception:
                self.reply(502, json.dumps({'error':'賽事清單暫時無法取得'},ensure_ascii=False).encode())
            return
        if path == '/registry.json' and (ROOT/'registry.json').exists():
            self.reply(200, (ROOT/'registry.json').read_bytes()); return
        m = re.fullmatch(r'/e/([A-Za-z0-9_-]{1,40})(/|/index\.html|/data\.json|/hero\.png)?', path)
        if m:
            slug, sub = m.group(1), m.group(2)
            if sub is None: self.send_response(302); self.send_header('Location', path+'/'); self.end_headers(); return
            d = ROOT/'events'/slug
            if not d.is_dir(): self.send_error(404); return
            if sub in ('/', '/index.html'): self.reply(200, (ROOT/'tournament.html').read_bytes(), 'text/html; charset=utf-8'); return
            f = d/('data.json' if sub == '/data.json' else 'hero.png')
            if not f.exists(): self.send_error(404); return
            self.reply(200, f.read_bytes(), 'application/json; charset=utf-8' if sub == '/data.json' else 'image/png'); return
        name = FILES.get(path)
        if not name: self.send_error(404); return
        kind = {'html':'text/html; charset=utf-8','png':'image/png','json':'application/json; charset=utf-8'}[name.rsplit('.',1)[1]]
        self.reply(200, (ROOT/name).read_bytes(), kind)
    def do_POST(self):
        path = self.path.split('?')[0]
        if coach_handle(self,path,'POST'): return
        if path not in ('/ping', '/individual/ping', '/team/ping', '/elementary/ping', '/individual/proxy'):
            self.send_error(404); return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 <= size <= 65536: raise ValueError()
            body = self.rfile.read(size)
        except ValueError:
            self.send_error(400); return
        if path.endswith('/ping'):
            try:
                cid = json.loads(body).get('id', '')
                if not isinstance(cid,str) or not re.fullmatch(r'[A-Za-z0-9]{6,64}',cid): raise ValueError()
            except (ValueError, AttributeError):
                self.send_error(400); return
            self.reply(200,json.dumps({'online':online_count(cid)}).encode()); return
        try:
            self.reply(200,fetch_api(body))
        except Exception:
            self.reply(502,json.dumps({'error':'個人賽官方即時資料暫時無法取得，請稍後重試。'},ensure_ascii=False).encode())

class Server(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)): return
        super().handle_error(request,client_address)

if __name__=='__main__':
    print(f'羽球賽事整合網站：http://localhost:{PORT}',flush=True)
    if not os.environ.get('PORT'):
        threading.Timer(1,lambda:webbrowser.open(f'http://localhost:{PORT}')).start()
    elementary_poller()
    Server(('0.0.0.0',PORT),Handler).serve_forever()
