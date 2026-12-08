# -*- coding: utf-8 -*-
"""自動抓取主辦平台（mylivescore）目前的羽球賽事清單：進行中／即將開打，供首頁選擇。
資料來源：POST https://mylivescore.tw/proxytoc.php  {"api":"mlist",...}（官方「賽事」頁使用的同一支 API）。
token 取自官方頁面請求；若日後失效，可用環境變數 MLS_TOKEN 覆蓋。取不到時沿用最近一次成功的結果，再不行用內建快照。"""
import json, os, re, time, threading, urllib.request
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
API = os.environ.get('MLS_API', 'https://mylivescore.tw/proxytoc.php')
TOKEN = os.environ.get('MLS_TOKEN', 'IgrxGRR4UZmWK%2FnvKU4D5fY3GQrMZEJrfJWj%2Fm6a2NWHxC2O%3A8303972')
TTL = 600
_lock = threading.Lock()
_cache = {'t': 0, 'data': None}
STATUS = {'8': '進行中', '6': '賽程已公布', '3': '賽程待公布', '2': '報名中', '1': '報名中'}   # 依官方列表觀察；未知代碼顯示為「即將開打」


def _post(year, status='2'):
    body = json.dumps({'M_Type': '0', 'M_Status': status, 'M_Area': '0', 'Year': str(year), 'Month': '', 'SContent': '',
                       'api': 'mlist', 'token': TOKEN}).encode()
    req = urllib.request.Request(API, data=body, headers={
        'Content-Type': 'text/plain;charset=UTF-8', 'Origin': 'https://mylivescore.tw', 'Referer': 'https://mylivescore.tw/matches.html',
        'User-Agent': 'Mozilla/5.0', 'X-Requested-With': 'XMLHttpRequest'})
    with urllib.request.urlopen(req, timeout=15) as r:
        j = json.loads(r.read().decode('utf-8'))
    if j.get('success') != '1': raise ValueError('mlist failed')
    return j['result']['info']


def _normalize(items, today):
    out, seen = [], set()
    for x in items:
        oid = str(x.get('OpenID', ''))
        name = x.get('MName', '')
        if not oid or oid in seen: continue
        if re.search(r'桌球|網球|籃球|排球|講習|研習|裁判', name): continue   # 排除非羽球賽事／講習
        if not re.search(r'羽|badminton|international|junior|open', name, re.I): continue
        a, b = x.get('Matchdate1') or '', x.get('Matchdate2') or ''
        if not re.match(r'\d{4}-\d\d-\d\d$', a): continue
        b = b if re.match(r'\d{4}-\d\d-\d\d$', b) else a
        if b < (today - timedelta(days=1)).isoformat(): continue     # 已結束者不列
        seen.add(oid)
        live = a <= today.isoformat() <= b
        st = '進行中' if live else ('即將開打' if a > today.isoformat() else '')
        out.append({'id': oid, 'name': name, 'start': a, 'end': b, 'venue': x.get('Venus', ''), 'live': live,
                    'state': st, 'official': STATUS.get(str(x.get('M_Status')), ''), 'pic': x.get('Site_Pic', ''),
                    'intl': bool(re.search(r'International|國際', name, re.I)),
                    'links': {'score': 'https://livescore.efsoft.net/gostlivescore.php?openid=%s&openExternalBrowser=1' % oid,
                              'result': 'https://livescore.efsoft.net/gostliveresult.php?openid=%s&openExternalBrowser=1' % oid,
                              'matches': 'https://livescore.efsoft.net/gostlivequery.php?openid=%s&openExternalBrowser=1' % oid}})
    out.sort(key=lambda e: (not e['live'], e['start'], e['name']))
    return out


INFO_API = os.environ.get('MLS_INFO_API', 'https://go.mylivescore.link/api/links.php')


def _info(oid):
    body = json.dumps({'OpenID': str(oid), 'api': 'matchinfo'}).encode()
    req = urllib.request.Request(INFO_API, data=body, headers={'Content-Type': 'application/json', 'Origin': 'https://go.mylivescore.link',
                                                                'Referer': 'https://go.mylivescore.link/', 'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=12) as r:
        j = json.loads(r.read().decode('utf-8'))
    li = j['linkinfo']
    return {'OpenID': str(oid), 'MName': li['M_name'], 'Matchdate1': li['start'], 'Matchdate2': li['end'], 'Venus': li.get('M_location', ''),
            'M_Status': li.get('M_status', '')}


def _known_ids():
    ids = []
    try: ids += [str(x['OpenID']) for x in _seed()['items']]
    except Exception: pass
    for f, key in (('discover_watch.json', None), ('registry.json', 'events')):
        try:
            j = json.loads((ROOT / f).read_text('utf8'))
            ids += [str(x) for x in j.get('ids', [])] if key is None else [str(e['openid']) for e in j['events'] if e.get('openid')]
        except Exception: pass
    return list(dict.fromkeys(ids))


def _refresh_known():
    from concurrent.futures import ThreadPoolExecutor
    seed = {str(x['OpenID']): x for x in _seed()['items']} if (ROOT / 'discover_seed.json').exists() else {}
    def one(i):
        try:
            x = _info(i)
            if i in seed: x['Site_Pic'] = seed[i].get('Site_Pic', '')
            return x
        except Exception: return None
    with ThreadPoolExecutor(8) as ex: res = [x for x in ex.map(one, _known_ids()) if x]
    if not res: raise ValueError('no info')
    return res


def _seed():
    return json.loads((ROOT / 'discover_seed.json').read_text('utf8'))


def discover(today=None):
    today = today or date.today()
    with _lock:
        if _cache['data'] and time.time() - _cache['t'] < TTL: return _cache['data']
    items, source, note = None, 'live', ''
    try:
        items = []
        for y in sorted({today.year, (today + timedelta(days=60)).year}): items += _post(y)
    except Exception as e:
        try:      # 完整清單被擋（Cloudflare）→ 逐一更新「已知賽事」（快照＋觀察清單＋已導入賽事）
            items, source = _refresh_known(), 'known'
            note = '官方完整清單目前無法取得；已逐一更新已知賽事的日期與狀態。新賽事需加入觀察清單（new_event.py watch）。'
        except Exception:
            with _lock: prev = _cache['data']
            if prev:
                return dict(prev, stale=True, note='官方清單暫時無法更新，顯示最近一次取得的資料。')
            s = _seed(); items, source = s['items'], 'seed'; note = '官方清單暫時無法連線，顯示內建快照（%s）。' % s.get('fetched', '')
    data = {'updated': int(time.time()), 'source': source, 'note': note, 'events': _normalize(items, today)}
    if source in ('live', 'known'):
        with _lock: _cache.update(t=time.time(), data=data)
    return data


def discover_payload():
    return json.dumps(discover(), ensure_ascii=False).encode('utf-8')


if __name__ == '__main__':
    d = discover()
    print(d['source'], d['note'])
    for e in d['events']: print(e['state'], e['start'], e['end'], e['id'], e['name'], '|', e['official'])
