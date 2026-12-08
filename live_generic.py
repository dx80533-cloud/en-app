# -*- coding: utf-8 -*-
"""任一賽事（openid）的「即時賽況籤表」資料：向主辦平台取全部場次與賽果，整理成通用格式。
賽程尚未公布（schedule 為空）時 ready=False，頁面顯示「準備中」並持續自動檢查。"""
import json, os, re, time, threading, urllib.request
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HOSTS = ['wks2', 'wks3', 'wks1']
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
FIX = os.environ.get('LIVE_FIXTURE_DIR')          # 測試用：從檔案讀取，不連網
_lock = threading.Lock()
_c = {}
RD_ORDER = ['R256', 'R128', 'R64', 'R32', 'R16', 'QF', 'SF', 'F']
RD_NAME = {'F': '決賽', 'SF': '準決賽', 'QF': '八強賽', 'R16': '16強', 'R32': '32強', 'R64': '64強', 'R128': '128強', 'R256': '256強'}
STAGE = [('QUALIFICATION', '資格賽'), ('QUALIFYING', '資格賽'), ('資格賽', '資格賽'), ('會內賽', '會內賽'), ('預賽', '預賽'), ('決賽', '決賽'), ('MAIN', '正賽')]
EVN = {'MS': '男子單打', 'WS': '女子單打', 'MD': '男子雙打', 'WD': '女子雙打', 'XD': '混合雙打'}


def _tw_today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def _post(url, body, headers, timeout=20):
    h = {'Accept': '*/*', 'User-Agent': UA}; h.update(headers)
    return urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h), timeout=timeout).read().decode('utf-8')


def known_ids():
    ids = set()
    try:
        import discover_backend as D
        ids |= set(D._known_ids())
        ids |= {e['id'] for e in D.discover()['events']}
    except Exception: pass
    return ids


def fetch_raw(oid):
    if FIX:
        return json.loads((Path(FIX) / ('matches_%s.json' % oid)).read_text('utf8'))
    body = json.dumps({'api': 'matches', 'Matchno': oid}).encode(); last = None
    for h in HOSTS:
        try:
            base = 'https://%s.mylivescore.tw' % h
            d = json.loads(_post(base + '/liveresultst/proxy_st.php', body, {'Content-Type': 'text/plain;charset=UTF-8', 'Origin': base,
                            'Referer': base + '/liveresultst/matchesst.html?openid=%s&openExternalBrowser=1' % oid}))
            if str(d.get('success')) == '1': return d
        except Exception as e: last = e
    raise last or RuntimeError('no host')


def split_name(g):
    base = re.sub(r'\[\d+\]$', '', g.strip())
    stage = ''
    for k, v in STAGE:
        if k in base.upper() or k in base:
            stage = v; base = re.sub(r'[-_ ]*' + re.escape(k) + r'[-_ ]*', '', base, flags=re.I).strip('-_ ') ; break
    ev = base
    m = re.match(r'^(MS|WS|MD|WD|XD)(?:[-_ ](.*))?$', base)
    if m: ev = EVN[m.group(1)] + (' ' + m.group(2) if m.group(2) else '')
    return ev, stage


def _started(s):
    if str(s.get('scoreA') or '0') != '0' or str(s.get('scoreB') or '0') != '0': return True
    for g in s.get('ScoreList') or []:
        for r in g.get('scoreinfo') or []:
            if str(r.get('scoreA') or '0') not in ('', '0') or str(r.get('scoreB') or '0') not in ('', '0'): return True
    return False


def _scores(s):
    out = []
    sl = s.get('ScoreList') or []
    if s.get('headgroup') == '團體': return ['%s-%s' % (s.get('scoreA') or 0, s.get('scoreB') or 0)] if _started(s) else []
    for r in (sl[0].get('scoreinfo') if sl else None) or []:
        a, b = str(r.get('scoreA', '')), str(r.get('scoreB', ''))
        if a.isdigit() and b.isdigit() and not (a == '0' and b == '0'): out.append('%s-%s' % (a, b))
    return out


def normalize(raw):
    S = (raw.get('result') or {}).get('schedule') or []
    groups = {}
    for s in S:
        gname = re.sub(r'\[\d+\]$', '', str(s.get('groupName', '')).strip())
        ev, stage = split_name(str(s.get('groupName', '')))
        win = {'A': 1, 'B': 2}.get(s.get('winner'), 0)
        a = (s.get('playerA') or s.get('teamA') or '').replace('\u3000', ' ').strip()
        b = (s.get('playerB') or s.get('teamB') or '').replace('\u3000', ' ').strip()
        bn = re.search(r'\[(\d+)\]$', str(s.get('groupName', '')).strip())
        m = {'key': str(s.get('groupName', '')).strip(), 'no': bn.group(1) if bn else str(s.get('match', '')), 'date': str(s.get('date') or '')[:10], 'time': str(s.get('time') or '')[:5], 'a': a, 'b': b,
             'win': win, 'sc': _scores(s), 'rd': str(s.get('matchtype') or ''), 'wo': '棄' in str(s.get('abstain') or ''),
             'st': 'done' if win else ('live' if _started(s) else 'sched')}
        G = groups.setdefault(gname, {'id': gname, 'event': ev, 'stage': stage, 'rounds': {}})
        G['rounds'].setdefault(m['rd'], []).append(m)
    out = []
    for G in groups.values():
        rds = []
        for rd, ms in G['rounds'].items():
            ms.sort(key=lambda x: (int(x['no']) if x['no'].isdigit() else 9999))
            rds.append({'rd': rd, 'label': RD_NAME.get(rd, rd), 'ms': ms})
        rds.sort(key=lambda r: RD_ORDER.index(r['rd']) if r['rd'] in RD_ORDER else -1)
        n = sum(len(r['ms']) for r in rds)
        done = sum(1 for r in rds for m in r['ms'] if m['st'] == 'done'); live = sum(1 for r in rds for m in r['ms'] if m['st'] == 'live')
        out.append({'id': G['id'], 'event': G['event'], 'stage': G['stage'], 'rounds': rds, 'n': n, 'done': done, 'live': live})
    out.sort(key=lambda g: (-g['live'], g['event'], g['stage']))
    return {'ready': bool(S), 'groups': out, 'dates': sorted({m['date'] for g in out for r in g['rounds'] for m in r['ms'] if m['date']})}


_RE_TG = re.compile(r'^(.+?\[\d+\])')


def courts(oid):
    """各場地「現在正在打／下一場」（官方即時分數頁同一支 API）：回傳 {live:{key:court}, next:{key:court}}。"""
    key = 'c' + oid; now = time.time()
    with _lock:
        c = _c.get(key)
        if c and now - c['t'] < 15: return c['v']
    out = {'live': {}, 'next': {}}
    try:
        if FIX:
            raise RuntimeError('fixture')
        last = None
        for h in HOSTS:
            try:
                base = 'https://%s.mylivescore.tw' % h
                hd = {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8', 'X-Requested-With': 'XMLHttpRequest', 'Origin': base,
                      'Referer': base + '/livescorest.php?openid=%s&openExternalBrowser=1' % oid}
                ms = json.loads(_post(base + '/match_st.php', ('matchid=%s' % oid).encode(), hd, 10))
                code = ms.get('MatchCode')
                if not code: continue
                for chr_, n in (('A', ms.get('Stadium1')), ('B', ms.get('Stadium2')), ('C', ms.get('Stadium3'))):
                    if str(n or '0') in ('', '0'): continue
                    d = json.loads(_post(base + '/JsonDecryptST.php', ('matchcode=%s&stadiumchr=%s' % (code, chr_)).encode(), hd, 10))
                    for ci in d.get('courtinfo') or []:
                        cn = str(ci.get('courtno', '')); cname = cn if chr_ == 'A' else chr_ + cn
                        m = _RE_TG.match(str(ci.get('teamgroup', '')))
                        if m: out['live'][m.group(1)] = cname
                        m2 = _RE_TG.match(str(ci.get('nextteamgroup', '')))
                        if m2: out['next'][m2.group(1)] = cname
                break
            except Exception as e: last = e
    except Exception: pass
    with _lock: _c[key] = {'t': now, 'v': out}
    return out


def players(oid):
    f = ROOT / 'events' / oid / 'players.json'
    try: return json.loads(f.read_text('utf8'))
    except Exception: return None


def info(oid):
    if FIX:
        try: return json.loads((Path(FIX) / ('info_%s.json' % oid)).read_text('utf8'))
        except Exception: return {}
    try:
        t = _post('https://go.mylivescore.link/api/links.php', json.dumps({'OpenID': oid, 'api': 'matchinfo'}).encode(),
                  {'Content-Type': 'application/json', 'Origin': 'https://go.mylivescore.link', 'Referer': 'https://go.mylivescore.link/'}, 12)
        li = json.loads(t)['linkinfo']
        return {'name': li['M_name'], 'venue': li.get('M_location', ''), 'start': li['start'], 'end': li['end'], 'status': li.get('M_status', '')}
    except Exception: return {}


def payload(oid):
    now = time.time()
    with _lock:
        c = _c.get(oid)
        if c and now - c['t'] < 20: return c['b']
    try:
        d = normalize(fetch_raw(oid)); err = ''
    except Exception as e:
        with _lock: prev = _c.get(oid)
        if prev:
            d = json.loads(prev['b']); d['stale'] = True; b = json.dumps(d, ensure_ascii=False).encode(); return b
        d, err = {'ready': False, 'groups': [], 'dates': []}, '官方賽況暫時無法取得'
    try:
        cs = courts(oid)
        for g in d['groups']:
            for r in g['rounds']:
                for m in r['ms']:
                    if m['st'] != 'done':
                        if m['key'] in cs['live']: m['court'] = cs['live'][m['key']]; m['st'] = 'live'
                        elif m['key'] in cs['next']: m['court'] = cs['next'][m['key']]; m['next'] = True
            g['live'] = sum(1 for r in g['rounds'] for m in r['ms'] if m['st'] == 'live')
        d['groups'].sort(key=lambda g: (-g['live'], g['event'], g['stage']))
    except Exception: pass
    pl = players(oid)
    if pl: d['players'] = pl
    d['openid'] = oid; d['updated'] = int(now); d['error'] = err; d['today'] = _tw_today()
    if oid not in _c or now - _c[oid].get('ti', 0) > 600:
        d['meta'] = info(oid); _c.setdefault(oid, {})['meta'] = d['meta']; _c[oid]['ti'] = now
    else: d['meta'] = _c[oid].get('meta', {})
    b = json.dumps(d, ensure_ascii=False).encode()
    with _lock: _c[oid].update(t=now, b=b)
    return b


def ready_map():
    """首頁用：哪些賽事官方已有場次資料（快取 2 分鐘）。"""
    now = time.time()
    with _lock:
        c = _c.get('ready')
        if c and now - c['t'] < 120: return c['v']
    import discover_backend as D
    from concurrent.futures import ThreadPoolExecutor
    ids = [e['id'] for e in D.discover()['events'] if e['live'] or e['start'] <= (datetime.now() + timedelta(days=7)).date().isoformat()]
    def one(i):
        try: return i, len((fetch_raw(i).get('result') or {}).get('schedule') or [])
        except Exception: return i, 0
    with ThreadPoolExecutor(6) as ex: v = dict(ex.map(one, ids))
    with _lock: _c['ready'] = {'t': now, 'v': v}
    return v


def streams(oid):
    """今天各場地的直播連結（YouTube 優先，其次 Twitch）。"""
    key = 's' + oid; now = time.time()
    with _lock:
        c = _c.get(key)
        if c and now - c['t'] < 120: return c['b']
    out = {}
    if not FIX:
        today = _tw_today()
        for h in HOSTS:
            try:
                base = 'https://%s.mylivescore.tw' % h
                t = _post(base + '/livelink_st.php', ('mid=%s&md=%s' % (oid, today)).encode(), {
                    'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8', 'X-Requested-With': 'XMLHttpRequest',
                    'Origin': base, 'Referer': base + '/livescorest.php?openid=%s&openExternalBrowser=1' % oid}, 10)
                d = json.loads(t.replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t'))
                if str(d.get('success')) == '1':
                    for r in d.get('result') or []:
                        u = (r.get('YTURL') or r.get('TWURL') or '').strip()
                        if u.startswith('https://') and r.get('CNO') not in (None, ''): out[str(r['CNO'])] = u
                    break
            except Exception: continue
    b = json.dumps({'date': _tw_today(), 'courts': out}, ensure_ascii=False).encode()
    with _lock: _c[key] = {'t': now, 'b': b}
    return b


if __name__ == '__main__':
    import sys
    d = json.loads(payload(sys.argv[1] if len(sys.argv) > 1 else '311479'))
    print(d['ready'], d['meta'], [(g['event'], g['stage'], g['n'], g['done'], g['live']) for g in d['groups']])
