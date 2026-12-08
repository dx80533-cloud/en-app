"""國小盃即時資料（向主辦方 mylivescore 取得，轉成頁面可直接套用的格式）。

資料來源（皆由主辦方頁面的 HAR 確認）：
1. 全部場次與賽果  POST https://wks3|wks2.mylivescore.tw/liveresultst/proxy_st.php  {"api":"matches","Matchno":"338839"}
2. 各場地「現在正在打／下一場」  POST https://wks1.mylivescore.tw/JsonDecryptST.php  matchcode=<MatchCode>&stadiumchr=A
   （官方即時分數頁每 10 秒更新一次；teamgroup 例：「四男團會內賽[12](3)1:1/0-0」）
3. 每個場地當天的 YouTube 直播  POST https://wks1.mylivescore.tw/livelink_st.php  mid=338839&md=YYYY-MM-DD
實際比賽場地以第 2 項為準（現場可能與賽程表的場地不同）；背景執行緒每 30 秒記錄一次，
比賽打完後仍記得它實際在哪個場地，供「觀看回放」使用。"""
import json, os, re, tempfile, threading, time, urllib.parse, urllib.request
from pathlib import Path
from datetime import datetime, timezone, timedelta

BASE = Path(__file__).resolve().parent
STATE_FILE = BASE / 'elementary_state.json'
SEED_FILE = BASE / 'elementary_streams_seed.json'     # 已知的直播連結（官方只提供「當天」的連結，過了就查不到）
def _load_event():
    """賽事設定放在 event.json；讀不到時沿用國小盃的預設值"""
    try:
        return json.loads((BASE / 'event.json').read_text(encoding='utf-8'))
    except Exception:
        return {}
_EV = _load_event()
_OFF = _EV.get('official') or {}
OPENID = str(_OFF.get('openid') or '338839')
HOSTS = list(_OFF.get('hosts') or ['wks2', 'wks3', 'wks1'])      # 實測 wks2 最穩（wks1、wks3 對伺服器端請求常被 Cloudflare 擋 403），依序嘗試
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'
CACHE_SEC = 45            # 全部場次的快取秒數
COURT_TTL = 15            # 場地現況的快取秒數
STALE_SEC = 600
_lock = threading.RLock()
_cache = {'t': 0, 'items': None}
_RE_GROUP = re.compile(r'^([四五六][男女][團單雙])(資格賽|會內賽)\[(\d+)\]$')
_RE_COURT = re.compile(r'^([四五六][男女][團單雙])\s*(資格賽|會內賽)\s*\[(\d+)\]')

# ───────── 場地現況、已觀察到的實際場地、直播連結（會寫入 elementary_state.json）─────────
_state = {'seen': {}, 'streams': {}}      # seen: 'ev|#12' -> {'court':'1','t':epoch}
_courts = {'t': 0, 'live': {}, 'next': {}}
_matchcode = {'t': 0, 'v': '115182'}
_streams_t = 0

def _load_state():
    for f, key in ((SEED_FILE, 'streams'), (STATE_FILE, None)):
        try:
            d = json.loads(f.read_text(encoding='utf-8'))
        except Exception:
            continue
        if key == 'streams':
            for k, v in d.items():
                _state['streams'].setdefault(k, {}).update(v)
        else:
            _state['seen'].update(d.get('seen') or {})
            for k, v in (d.get('streams') or {}).items():
                _state['streams'].setdefault(k, {}).update(v)
_load_state()

def _save_state():
    try:
        fd, tmp = tempfile.mkstemp(dir=str(BASE), suffix='.tmp')
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(_state, fh, ensure_ascii=False)
        os.replace(tmp, STATE_FILE)
    except Exception:
        pass        # 唯讀檔案系統時略過，只是重啟後會忘記實際場地

def _post(url, body, headers, timeout=15):
    h = {'Accept': '*/*', 'Accept-Language': 'zh-TW,zh;q=0.9,en;q=0.8', 'User-Agent': UA}
    h.update(headers)
    req = urllib.request.Request(url, data=body, headers=h)
    return urllib.request.urlopen(req, timeout=timeout).read().decode('utf-8')

# ───────── 1. 全部場次與賽果 ─────────
def fetch_official():
    body = json.dumps({'api': 'matches', 'Matchno': OPENID}).encode()
    last = None
    for h in HOSTS:
        try:
            ref = 'https://%s.mylivescore.tw/liveresultst/matchesst.html?openid=%s&openExternalBrowser=1' % (h, OPENID)
            d = json.loads(_post('https://%s.mylivescore.tw/liveresultst/proxy_st.php' % h, body,
                                 {'Content-Type': 'text/plain;charset=UTF-8', 'Origin': 'https://%s.mylivescore.tw' % h, 'Referer': ref}, 20))
            if (d.get('result') or {}).get('schedule'):
                return d
            last = RuntimeError('empty schedule from ' + h)
        except Exception as e:
            last = e
    raise last

def _md(date):
    m = re.match(r'^(\d{4})-(\d{1,2})-(\d{1,2})', str(date or ''))
    return '%d/%d' % (int(m.group(2)), int(m.group(3))) if m else ''

def team_detail(sl):
    """團體賽「詳細比分」：每一場（單打／雙打）的雙方選手與各局比分。官方 ScoreList：game → scoreinfo(各局 memberA/memberB/scoreA/scoreB)"""
    out = []
    for g in sl or []:
        rounds, a, b, wa, wb = [], '', '', 0, 0
        for r in g.get('scoreinfo') or []:
            sa, sb = str(r.get('scoreA', '')), str(r.get('scoreB', ''))
            a, b = r.get('memberA') or a, r.get('memberB') or b
            if (sa in ('', '0') and sb in ('', '0')) or not (sa.isdigit() and sb.isdigit()):
                continue
            rounds.append('%s-%s' % (sa, sb))
            wa += int(sa) > int(sb); wb += int(sb) > int(sa)
        if rounds:
            out.append({'g': str(g.get('game', '')), 'a': a, 'b': b, 'r': rounds, 'wa': wa, 'wb': wb, 'min': str(g.get('times') or '')})
    return out

def normalize(raw):
    """官方每場：groupName 如「六女團資格賽[10]」→ 項目＋Q#10；winner A/B；abstain 如「A:傷棄」「雙棄」。"""
    items = []
    for s in (raw.get('result') or {}).get('schedule') or []:
        m = _RE_GROUP.match(str(s.get('groupName', '')).strip())
        if not m:
            continue
        team = s.get('headgroup') == '團體'
        sa, sb = str(s.get('scoreA') or '0'), str(s.get('scoreB') or '0')
        win = {'A': 1, 'B': 2}.get(s.get('winner'))
        scores = []
        if team:
            if win or sa != '0' or sb != '0':
                scores = ['%s-%s' % (sa, sb)]
        else:
            sl = s.get('ScoreList') or []
            for r in (sl[0].get('scoreinfo') if sl else None) or []:
                a, b = str(r.get('scoreA', '')), str(r.get('scoreB', ''))
                if a in ('', '0') and b in ('', '0'):
                    continue
                if not (a.isdigit() and b.isdigit()):
                    continue                  # 棄權場次官方會填「棄」等文字，不當作比分顯示
                scores.append('%s-%s' % (a, b))
        started = bool(win) or bool(scores) or sa != '0' or sb != '0'
        items.append({
            'event': m.group(1),
            'no': ('Q#' if m.group(2) == '資格賽' else '#') + m.group(3),
            'date': _md(s.get('date')), 'time': str(s.get('time') or '')[:5],
            'status': 'done' if win else ('live' if started else 'sched'),
            'winner': win, 'scores': scores,
            'walkover': '棄' in str(s.get('abstain') or '')}
            | ({'detail': team_detail(s.get('ScoreList'))} if team and s.get('ScoreList') else {}))
    return items

def _matches_cached():
    now = time.time()
    with _lock:
        if _cache['items'] is not None and now - _cache['t'] < CACHE_SEC:
            return _cache['items']
    try:
        items = normalize(fetch_official())
        with _lock:
            _cache['t'], _cache['items'] = now, items
        return items
    except Exception:
        with _lock:
            if _cache['items'] is not None and now - _cache['t'] < STALE_SEC:
                return _cache['items']
        raise

# ───────── 2. 各場地現況 ─────────
def _get_matchcode():
    now = time.time()
    if now - _matchcode['t'] > 3600:
        try:
            d = json.loads(_post('https://wks1.mylivescore.tw/match_st.php', urllib.parse.urlencode({'matchid': OPENID}).encode(),
                                 {'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://wks1.mylivescore.tw'}, 10))
            if d.get('MatchCode'):
                _matchcode['v'] = str(d['MatchCode'])
        except Exception:
            pass
        _matchcode['t'] = now
    return _matchcode['v']

def fetch_courts():
    body = urllib.parse.urlencode({'matchcode': _get_matchcode(), 'stadiumchr': 'A'}).encode()
    text = _post('https://wks1.mylivescore.tw/JsonDecryptST.php', body, {
        'Content-Type': 'application/x-www-form-urlencoded', 'Origin': 'https://wks1.mylivescore.tw',
        'Referer': 'https://wks1.mylivescore.tw/livescorest.php?openid=%s&openExternalBrowser=1' % OPENID}, 10)
    if not text.strip() or text.startswith('讀取檔案時發生錯誤'):
        return []
    return json.loads(text).get('courtinfo') or []

def parse_courts(info):
    live, nxt = {}, {}
    for c in info:
        cno = str(c.get('courtno') or '').strip()
        if not cno:
            continue
        for field, dest in (('teamgroup', live), ('nextteamgroup', nxt)):
            m = _RE_COURT.match(str(c.get(field) or '').strip())
            if m:
                dest[m.group(1) + '|' + ('Q#' if m.group(2) == '資格賽' else '#') + m.group(3)] = cno
    return live, nxt

def refresh_courts(force=False):
    now = time.time()
    with _lock:
        if not force and now - _courts['t'] < COURT_TTL:
            return
        _courts['t'] = now          # 先佔位，避免同時間多個請求重複打官方
    try:
        live, nxt = parse_courts(fetch_courts())
    except Exception:
        return                      # 官方暫時連不上：沿用上一次的現況
    dirty = False
    with _lock:
        _courts['live'], _courts['next'] = live, nxt
        for k, cno in live.items():
            if _state['seen'].get(k, {}).get('court') != cno:
                _state['seen'][k] = {'court': cno, 't': int(now)}
                dirty = True
        if dirty:
            _save_state()

def live_payload():
    refresh_courts()
    items = [dict(x) for x in _matches_cached()]
    with _lock:
        live, nxt, seen = dict(_courts['live']), dict(_courts['next']), dict(_state['seen'])
    for it in items:
        k = it['event'] + '|' + it['no']
        if it['status'] != 'done' and k in live:
            it['status'], it['court'] = 'live', live[k]            # 現在正在這個場地打
        elif it['status'] == 'sched' and k in nxt:
            it['status'], it['court'] = 'next', nxt[k]             # 已排在這個場地的下一場
        elif k in seen:
            it['court'] = seen[k]['court']                         # 曾經觀察到的實際場地
    return json.dumps({'matches': items, 'updated': int(time.time())}, ensure_ascii=False).encode('utf-8')

# ───────── 3. 每場地當天的 YouTube 直播 ─────────
LIVELINK_API = 'https://wks1.mylivescore.tw/livelink_st.php'
def _date_range():
    from datetime import date, timedelta
    try:
        a = date.fromisoformat(_EV['start']); b = date.fromisoformat(_EV['end'])
        return [(a + timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]
    except Exception:
        return ['2026-12-%02d' % d for d in range(4, 16)]      # 預設：12/4 ～ 12/15
DATES = _date_range()
STREAM_REFRESH_SEC = 300

def _post_livelink(md):
    last = None
    for h in HOSTS:                       # 與賽果同樣：某個主機失敗就換下一個（順序見 event.json）
        try:
            base = 'https://%s.mylivescore.tw' % h
            text = _post(base + '/livelink_st.php', ('mid=%s&md=%s' % (OPENID, md)).encode(), {
                'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8', 'X-Requested-With': 'XMLHttpRequest',
                'Origin': base, 'Referer': base + '/livescorest.php?openid=%s&openExternalBrowser=1' % OPENID}, 10)
            d = json.loads(text.replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t'))   # 與官方頁相同的前處理
            if str(d.get('success')) == '1' and d.get('result'):
                return d
            last = d
        except Exception as ex:
            last = {'success': 0, 'err': str(ex)}
    return last or {'success': 0}

def _links_for(md):
    try:
        d = _post_livelink(md)
        if str(d.get('success')) != '1':
            return {}
        out = {}
        for r in d.get('result') or []:
            url = str(r.get('YTURL') or '').strip()
            if url.startswith('https://') and r.get('CNO') not in (None, ''):
                out[str(r['CNO'])] = url
        return out
    except Exception:
        return {}

def refresh_streams(force=False):
    global _streams_t
    from concurrent.futures import ThreadPoolExecutor
    now = time.time()
    with _lock:
        if not force and now - _streams_t < STREAM_REFRESH_SEC:
            return
        _streams_t = now
    with ThreadPoolExecutor(max_workers=6) as ex:
        res = list(ex.map(_links_for, DATES))
    dirty = False
    with _lock:
        for md, links in zip(DATES, res):
            if not links:
                continue                  # 官方只回傳當天的連結：沒有就保留先前記下的
            key = '%d/%d' % (int(md[5:7]), int(md[8:10]))
            if _state['streams'].get(key) != links:
                _state['streams'][key] = links; dirty = True
        if dirty:
            _save_state()

_today_t = 0
def refresh_today(force=False):
    """官方只提供「當天」的直播連結，且常在賽前才上傳：每 45 秒補抓一次今天與明天，不必等整體 10 分鐘更新。"""
    global _today_t
    now = time.time()
    with _lock:
        if not force and now - _today_t < 45:
            return
        _today_t = now
    import datetime as _dt
    tw = _dt.datetime.utcnow() + _dt.timedelta(hours=8)
    dirty = False
    for off in (0, 1):
        d = tw + _dt.timedelta(days=off); md = d.strftime('%Y-%m-%d')
        if md not in DATES:
            continue
        links = _links_for(md)
        if not links:
            continue
        key = '%d/%d' % (d.month, d.day)
        with _lock:
            if _state['streams'].get(key) != links:
                _state['streams'][key] = links; dirty = True
    if dirty:
        with _lock:
            _save_state()

def streams_payload():
    refresh_today()
    refresh_streams()
    with _lock:
        return json.dumps(_state['streams'], ensure_ascii=False).encode('utf-8')

def _ended(grace_days=0):
    from datetime import date, timedelta
    try: return date.today() > date.fromisoformat(_EV['end']) + timedelta(days=grace_days)
    except Exception: return False

def start_poller():
    """背景每 30 秒記錄各場地現況（每 10 分鐘更新一次直播連結），讓比賽打完後仍知道實際場地。"""
    def loop():
        n = 0
        while True:
            if _ended(2):          # 賽事結束後 2 天停止背景輪詢（頁面仍可查詢，成績維持最後狀態）
                time.sleep(3600); continue
            try: refresh_courts(force=True)
            except Exception: pass
            try: refresh_today(force=True)
            except Exception: pass
            if n % 20 == 0:
                try: refresh_streams(force=True)
                except Exception: pass
            n += 1
            time.sleep(30)
    threading.Thread(target=loop, daemon=True).start()
