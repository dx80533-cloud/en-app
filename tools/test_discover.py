#!/usr/bin/env python3
"""賽事清單自動抓取測試：用官方實際回應（HAR 擷取）當假伺服器，驗證請求格式、過濾、分類、快取與失敗備援。"""
import sys, os, json, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from datetime import date
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
FX = json.loads((ROOT / 'tools/fixtures/mlist.json').read_text('utf8'))
seen = []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        q = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if q.get('api') == 'matchinfo':
            allv = [x for v in FX.values() for x in v]; x = next((x for x in allv if x['OpenID'] == q['OpenID']), None)
            b = json.dumps({'linkinfo': {'M_name': x['MName'], 'start': x['Matchdate1'], 'end': x['Matchdate2'], 'M_location': x['Venus'], 'M_status': x['M_Status']}} if x else {}, ensure_ascii=False).encode()
            if not x: self.send_response(500); self.end_headers(); return
            self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
        seen.append((q, self.headers.get('Origin'), self.headers.get('Content-Type')))
        if os.environ.get('FAIL'): self.send_response(500); self.end_headers(); return
        info = FX.get('%s_%s' % (q['M_Status'], q['Year']), [])
        b = json.dumps({'success': '1', 'result': {'info': info}}, ensure_ascii=False).encode()
        self.send_response(200); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
srv = HTTPServer(('127.0.0.1', 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
os.environ['MLS_API'] = 'http://127.0.0.1:%d/proxytoc.php' % srv.server_port
os.environ['MLS_INFO_API'] = 'http://127.0.0.1:%d/links.php' % srv.server_port
import discover_backend as D
fails = 0
def ok(c, m):
    global fails
    print(('  ✔ ' if c else '  ✘ ') + m); fails += (not c)
d = D.discover(date(2026, 12, 8))
ev = d['events']
ok(d['source'] == 'live' and len(seen) >= 1, '向官方 API 取得（%d 次請求）' % len(seen))
ok(seen[0][0]['api'] == 'mlist' and seen[0][1] == 'https://mylivescore.tw' and 'text/plain' in seen[0][2] and seen[0][0]['token'], '請求格式與官方頁相同（api=mlist、Origin、text/plain、token）')
ok(any(e['id'] == '338839' and e['live'] for e in ev), '國小盃判定為「進行中」')
ok(any(e['id'] == '311479' and e['intl'] and e['live'] for e in ev), 'Taipei Junior International Series 判定為「國際賽」且進行中')
ok(not any('桌球' in e['name'] or '講習' in e['name'] for e in ev), '排除桌球與教練講習')
ok(all(e['end'] >= '2026-12-07' for e in ev), '已結束賽事不列出')
ok([e['live'] for e in ev] == sorted([e['live'] for e in ev], reverse=True), '進行中排在最前面，其後依開賽日')
ok(len({e['id'] for e in ev}) == len(ev), '賽事不重複')
n = len(seen); D.discover(date(2026, 12, 8)); ok(len(seen) == n, '10 分鐘內使用快取，不重複請求官方')
# 失敗備援
D._cache.update(t=0)
os.environ['FAIL'] = '1'
orig_post = D._post
d2 = D.discover(date(2026, 12, 8)); ok(d2['source'] == 'known' and {e['id'] for e in d2['events']} >= {e['id'] for e in ev if e['id'] in {x['OpenID'] for x in D._seed()['items']}}, '完整清單被擋（500/403）→ 改為逐一更新已知賽事（%d 場）' % len(d2['events']))
ok(any(e['id'] == '338839' and e['live'] for e in d2['events']), '逐一更新後國小盃仍為進行中')
D._cache.update(t=0)
D._info = lambda i: (_ for _ in ()).throw(OSError('down'))
d2b = D.discover(date(2026, 12, 8)); ok(d2b.get('stale') and d2b['events'], '兩種來源都失敗 → 沿用上次結果並標示')
D._cache.update(t=0, data=None)
d3 = D.discover(date(2026, 12, 8)); ok(d3['source'] == 'seed' and d3['events'], '從未成功且全部失敗 → 使用內建快照（%d 場）' % len(d3['events']))
print('\n' + ('✘ 失敗 %d 項' % fails if fails else '✔ 全部通過')); sys.exit(1 if fails else 0)
