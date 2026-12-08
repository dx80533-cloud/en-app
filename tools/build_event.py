"""由 event.json ＋ 主辦方賽程表，產生頁面資料並寫入 elementary.html。

用法（在專案根目錄）：
    python3 tools/build_event.py [賽程表.xlsx]        # 省略則用 event.json 的 schedule_file（放在專案根目錄或上層）
    python3 tools/build_event.py --check              # 只驗證、不寫檔

流程：解析籤表 → 解析場地分配表 → 驗證 → 寫入 data.json 與頁面（資料行與設定行）。
換新賽事：改 event.json、放入新的賽程表 xlsx，執行本指令即可；PDF 請先轉成 xlsx（見 tools/README.md）。"""
import json, re, subprocess, sys, datetime, collections
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))


def load_config():
    return json.loads((ROOT / 'event.json').read_text(encoding='utf-8'))


def find_xlsx(cfg, arg):
    if arg:
        return Path(arg)
    for d in (ROOT, ROOT.parent, Path('/mnt/user-data/uploads')):
        p = d / cfg['schedule_file']
        if p.exists():
            return p
    sys.exit('找不到賽程表：' + cfg['schedule_file'])


def real_matches(D):
    """籤表中真正會比賽的場次（兩邊都可能有人，輪空不算）"""
    M = D['mt']; memo = {}
    def poss(ev, ref):
        if ref[0] == 'e': return 1
        if ref[0] == 'm': return pm(ev + '|' + ref[1])
        return 0
    def pm(full):
        if full in memo: return memo[full]
        m = M[full]; ev = full.split('|')[0]
        a, b = poss(ev, m['c'][0]), poss(ev, m['c'][1])
        memo[full] = (a + b) if (a and b) else (a or b)
        return memo[full]
    return {k for k, m in M.items() if poss(k.split('|')[0], m['c'][0]) and poss(k.split('|')[0], m['c'][1])}


def validate(D, S, cfg):
    problems, notes = [], []
    evs = {e['id']: e for e in D['events']}
    cnt = collections.Counter(e[0] for e in D['ent'])
    for e in D['events']:
        if e['n'] and cnt[e['id']] != e['n']:
            problems.append('參賽數不符：%s 標題 %s%s，解析到 %d' % (e['id'], e['n'], e['unit'], cnt[e['id']]))
    M = D['mt']
    for k, m in M.items():
        for c in m['c']:
            if c[0] == 'x': problems.append('資格賽出線位置無法對應：%s → %s' % (k, c))
            if c[0] == 'm' and (k.split('|')[0] + '|' + c[1]) not in M: problems.append('找不到上一場：%s → %s' % (k, c[1]))
    finals = collections.Counter(k.split('|')[0] for k, m in M.items() if m.get('f'))
    for ev in evs:
        if finals[ev] != 1: problems.append('決賽數量異常：%s 有 %d 個決賽' % (ev, finals[ev]))
    real = real_matches(D)
    unsched = sorted(real - set(S)); extra = sorted(set(S) - real)
    if unsched: problems.append('籤表有比賽但場地分配表沒排：%d 場，例 %s' % (len(unsched), unsched[:5]))
    if extra: problems.append('場地分配表有、籤表沒有（或為輪空）：%d 場，例 %s' % (len(extra), extra[:5]))
    days = sorted({v[0] for v in S.values()}, key=lambda x: tuple(map(int, x.split('/'))))
    notes.append('項目 %d｜參賽 %d｜籤表場次 %d（實際比賽 %d）｜已排程 %d｜日期 %s～%s（%d 天）' % (
        len(evs), len(D['ent']), len(M), len(real), len(S), days[0] if days else '-', days[-1] if days else '-', len(days)))
    return problems, notes


def inject(page, D, S, cfg):
    s = page.read_text(encoding='utf-8')
    def sub1(pat, repl, flags=0):
        nonlocal s
        s, n = re.subn(pat, lambda m: repl, s, count=1, flags=flags)
        if n != 1: sys.exit('頁面找不到要替換的位置：' + pat[:40])
    dump = lambda o: json.dumps(o, ensure_ascii=False, separators=(',', ':'))
    sub1(r'(?m)^var SCHED = .*$', 'var SCHED = ' + dump(S) + ';')
    sub1(r'(?m)^var D = .*$', 'var D = ' + dump(D) + ';')
    o = cfg['official']
    ot = lambda h, p: 'https://%s.mylivescore.tw/%s?openid=%s&openExternalBrowser=1' % (h, p, o['openid'])
    sub1(r"(?m)^var OFFICIAL_LINKS = \{.*?\};", "var OFFICIAL_LINKS = {score:'%s', search:'%s', youtube:''};" % (
        ot(o['score_host'], 'livescorest.php'), ot(o['search_host'], 'liveresultst/matchesst.html')))
    sub1(r"(?m)^var PRIORITY=\[.*?\];", 'var PRIORITY=' + dump(cfg['priority_schools']) + ';')
    s0, e0 = (datetime.date.fromisoformat(cfg['start']), datetime.date.fromisoformat(cfg['end']))
    sub1(r'<div class="eyebrow">.*?</div>', '<div class="eyebrow">%s</div>' % cfg['name'])
    sub1(r'<div class="eyebrow">.*?</div>', '<div class="eyebrow">%s</div>' % cfg['name'])
    meta = '團體賽＋個人賽 · %d 年 %d 月 %d 日–%d 月 %d 日 · %s · %s 賽程版 · 臺灣時間' % (
        s0.year, s0.month, s0.day, e0.month, e0.day, cfg['venue'], cfg['schedule_version'])
    s, n = re.subn(r'(<p class="headmeta">).*?(</p>)', lambda m: m.group(1) + meta + m.group(2), s, count=1)
    if n != 1: sys.exit('頁面找不到 headmeta')
    sub1(r"(?m)^var XL_NOTE='.*?';", "var XL_NOTE='資料來源：主辦方 %s 版賽程表\\n(If Win)為預估場次，實際以現場叫號為準';" % cfg['schedule_version'])
    try:
        ver = json.loads((ROOT / 'version.json').read_text(encoding='utf-8'))
        foot = 'Copyright © JJ Lin　｜　通用賽事版 v%s' % ver['version']
        s, n = re.subn(r'<footer>.*?</footer>', lambda m: '<footer>' + foot + '</footer>', s, count=1)
        s = re.sub(r'<meta name="app-version" content="[^"]*">', '', s)
        s = s.replace('<head>', '<head>\n<meta name="app-version" content="%s">' % ver['version'], 1)
    except FileNotFoundError:
        pass
    page.write_text(s, encoding='utf-8')


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    check_only = '--check' in sys.argv
    cfg = load_config(); xlsx = find_xlsx(cfg, args[0] if args else None)
    import parse_bracket, parse_schedule
    parse_bracket.SRC = str(xlsx)
    ev_list, entries, matches, rep = parse_bracket.build()
    D = parse_bracket.to_data(ev_list, entries, matches)
    S, srep = parse_schedule.parse(str(xlsx), cfg.get('schedule_sheet', '場地分配表'))
    problems, notes = validate(D, S, cfg)
    if srep['duplicates']: problems.append('場地分配表有重複排程：%s' % srep['duplicates'][:3])
    print('賽程表：', xlsx.name)
    for n in notes: print(' ', n)
    if srep['unrecognized']: print('  （場地分配表有 %d 格非場次文字，已略過：%s）' % (len(srep['unrecognized']), srep['unrecognized'][:3]))
    if problems:
        print('⚠ 發現 %d 個問題：' % len(problems))
        for p in problems: print('  -', p)
    else:
        print('✔ 驗證通過')
    if check_only: return 1 if problems else 0
    (ROOT / 'data.json').write_text(json.dumps({'D': D, 'SCHED': S}, ensure_ascii=False), encoding='utf-8')
    inject(ROOT / 'elementary.html', D, S, cfg)
    print('已寫入 data.json 與 elementary.html')
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
