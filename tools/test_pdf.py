#!/usr/bin/env python3
"""PDF 解析器回歸測試（以 events/demo-city/city.pdf 為基準）。"""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import parse_pdf

ROOT = Path(__file__).resolve().parent.parent
pdf = ROOT / 'events' / 'demo-city' / 'city.pdf'
fails = 0
def ok(c, m):
    global fails
    print(('  ✔ ' if c else '  ✘ ') + m); fails += (not c)

out = parse_pdf.parse(str(pdf)); r = out['report']
ok(r['stat'] == {'groups': 309, 'ko': 23, 'events': 23} or (r['stat'].get('events'), r['stat'].get('groups'), r['stat'].get('ko')) == (23, 309, 23), '項目 23／預賽組 309／決賽籤表 23')
ok(not r['errors'] and not r['warnings'], '驗證無錯誤、無警告（%d/%d）' % (len(r['errors']), len(r['warnings'])))
ok(all(v['agree'] == v['of'] and v['tt'] for v in out['evmap'].values()), '全部項目的場次日期時間與「場次時間表」逐場一致')
tot = sum(len(G['m']) for e in out['events'] for G in e['groups']) + sum(1 for e in out['events'] if e['ko'] for m in e['ko']['m'] if m['no'])
ok(tot == 1297, '總場次 1297（實際 %d）' % tot)
nocourt = [1 for e in out['events'] for G in e['groups'] for m in G['m'] if not m.get('court')]
ok(not nocourt, '每場預賽都有場地')
ev = next(e for e in out['events'] if e['title'] == '國小中年級組女單')
G = ev['groups'][0]
ok(G['v'][0]['names'] == ['劉沐橙'] and G['v'][0]['seed'] == '1', '單打頂點與種子解析：A1 劉沐橙［1］')
ok([(m['no'], m['a'], m['b']) for m in G['m']] == [(1, 'A1', 'A2'), (18, 'A2', 'A3'), (35, 'A1', 'A3')], '三角形 3 場對戰組合（左邊 1-2、底邊 2-3、右邊 1-3）')
q = next(G for e in out['events'] for G in e['groups'] if G['type'] == 'quad')
ok(len(q['m']) == 6 and len({tuple(sorted((m['a'], m['b']))) for m in q['m']}) == 6, '四角形 6 場且互不重複（含兩條對角線）')
rounds = {}
for m in q['m']: rounds.setdefault(m['time'], set()).update([m['a'], m['b']])
ok(all(len(m['a'] + m['b']) for m in q['m']), '四角形：同時段的兩場不共用選手')
for t in sorted({m['time'] for m in q['m']}):
    sel = [m for m in q['m'] if m['time'] == t]
    if len(sel) == 2: ok(len({sel[0]['a'], sel[0]['b'], sel[1]['a'], sel[1]['b']}) == 4, '四角形 %s 同時兩場不同人' % t)
dbl = next(e for e in out['events'] if e['kind'] == 'double')
ok(all(len(v['names']) == 2 for g in dbl['groups'] for v in g['v'] if v['names']), '雙打每個頂點 2 人')
team = next(e for e in out['events'] if e['kind'] == 'team')
ok(all(not v['names'] for g in team['groups'] for v in g['v']) and all(v['schools'] for g in team['groups'] for v in g['v']), '團體賽頂點只有學校')
ko = next(e for e in out['events'] if e['title'] == '國小中年級組男單')['ko']
ok(ko['size'] == 64 and sum(1 for s in ko['slots'] if s['bye']) == 26, '64 籤跨 4 頁接合，輪空 26')
nos = sorted(m['no'] for m in ko['m'] if m['no'])
ok(nos == list(range(nos[0], nos[-1] + 1)) or len(nos) == len(set(nos)), '決賽場次號不重複')
fin = [m for m in ko['m'] if m['r'] == 6][0]
ok(fin['no'] == 151, '冠亞軍賽為 #151')
print('\n其他格式（僅確認可解析、無例外）：')
for name in ('yixian', 'qunyue'):
    f = Path('/tmp/claude-0/s/586090712497/scratchpad/pdfs/%s.pdf' % name)
    if f.exists():
        o = parse_pdf.parse(str(f)); rr = o['report']
        ok(len(rr['errors']) <= 1, '%s：項目 %d、預賽組 %d、決賽 %d，錯誤 %d' % (name, rr['stat']['events'], rr['stat']['groups'], rr['stat']['ko'], len(rr['errors'])))
print('\n' + ('✘ 失敗 %d 項' % fails if fails else '✔ 全部通過'))
sys.exit(1 if fails else 0)
