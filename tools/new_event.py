#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""導入新賽事（PDF 賽程）：解析→驗證→寫入 events/<slug>/ → 登錄 registry.json。

  python3 tools/new_event.py add  --pdf 賽程.pdf --slug summer2027 --name "116年XX盃" --short "XX盃" \\
        --venue "XX體育館" --start 2027-06-01 --end 2027-06-05 [--priority 麗林國小,...] [--hidden] [--allow-errors]
  python3 tools/new_event.py update --slug summer2027 --pdf 新版賽程.pdf      # 賽程改版：重新解析覆蓋 data.json
  python3 tools/new_event.py list                                            # 列出已登錄賽事與狀態
  python3 tools/new_event.py archive --slug elementary                       # 手動標記為「已結束・保留查詢」
  python3 tools/new_event.py remove --slug summer2027                        # 從首頁移除（檔案保留）
"""
import argparse, json, sys, datetime, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'tools'))
import parse_pdf

REG = ROOT / 'registry.json'


def load_reg():
    return json.loads(REG.read_text('utf8')) if REG.exists() else {'events': []}


def save_reg(r):
    REG.write_text(json.dumps(r, ensure_ascii=False, indent=2) + '\n', 'utf8')


def status(e, today=None):
    today = today or datetime.date.today().isoformat()
    if e.get('archived'): return 'ended'
    if today < e['start']: return 'upcoming'
    if today > e['end']: return 'ended'
    return 'live'


def build(pdf, meta):
    out = parse_pdf.parse(str(pdf))
    rep = out['report']
    data = {
        'meta': dict(meta, source=Path(pdf).name, generated=datetime.date.today().isoformat(),
                     pdf_title=out['title'], dates=out['dates'], venue_pdf=out.get('venue', '')),
        'events': [{k: v for k, v in e.items() if k != 'tt'} | {'tt': e.get('tt')} for e in out['events']],
        'report': rep,
    }
    return data


def report_text(data):
    r = data['report']
    L = ['賽事：%s' % data['meta'].get('name'), '來源：%s' % data['meta'].get('source'),
         '項目 %s、預賽組 %s、決賽籤表 %s' % (r['stat'].get('events'), r['stat'].get('groups'), r['stat'].get('ko')),
         '錯誤 %d 筆、警告 %d 筆' % (len(r['errors']), len(r['warnings'])), '']
    L += ['[錯誤] ' + e for e in r['errors']] + ['[警告] ' + w for w in r['warnings']]
    return '\n'.join(L) + '\n'


def cmd_add(a, update=False):
    slug = a.slug
    d = ROOT / 'events' / slug
    reg = load_reg()
    cur = next((e for e in reg['events'] if e['slug'] == slug), None)
    if update and not cur: sys.exit('找不到賽事 ' + slug)
    if not update and cur: sys.exit('slug 已存在；要改版請用 update')
    meta = {'slug': slug}
    if getattr(a, 'openid', None): meta['openid'] = a.openid
    if update:
        meta.update({k: cur[k] for k in ('name', 'short', 'venue', 'start', 'end', 'openid') if k in cur}); meta['priority'] = cur.get('priority', [])
    else:
        meta.update(name=a.name, short=a.short or a.name, venue=a.venue or '', start=a.start, end=a.end,
                    priority=[s for s in (a.priority or '').split(',') if s])
    data = build(a.pdf, meta)
    rep = data['report']
    print(report_text(data))
    if rep['errors'] and not a.allow_errors:
        sys.exit('驗證有錯誤，未寫入。修正 PDF/解析器，或確認可接受後加 --allow-errors。')
    d.mkdir(parents=True, exist_ok=True)
    (d / 'data.json').write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), 'utf8')
    (d / '驗證報告.txt').write_text(report_text(data), 'utf8')
    shutil.copyfile(a.pdf, d / Path(a.pdf).name)
    if getattr(a, 'hero', None):
        shutil.copyfile(a.hero, d / 'hero.png'); data['meta']['hero'] = True
        (d / 'data.json').write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':')), 'utf8')
    if not update:
        n_ev = len(data['events']); n_g = rep['stat'].get('groups', 0)
        reg['events'].append({'slug': slug, 'type': 'rr', 'name': meta['name'], 'short': meta['short'], 'venue': meta['venue'],
                              'start': meta['start'], 'end': meta['end'], 'url': '/e/%s/' % slug, 'hidden': bool(a.hidden), 'openid': a.openid or '',
                              'cards': [{'tag': 'TOURNAMENT · 賽事查詢', 'title': meta['name'],
                                         'desc': '%d 個項目、%d 個預賽小組；%s – %s，%s。提供選手/學校搜尋、預賽組別與對手、場次時間場地、決賽籤表。' % (
                                             n_ev, n_g, meta['start'][5:].replace('-', '/'), meta['end'][5:].replace('-', '/'), meta['venue']),
                                         'href': '/e/%s/' % slug, 'btn': '進入賽事'}]})
        save_reg(reg)
    print('已寫入 events/%s/（data.json、驗證報告.txt、原始賽程）%s' % (slug, '' if update else '並登錄 registry.json'))


def main():
    ap = argparse.ArgumentParser(); sp = ap.add_subparsers(dest='cmd', required=True)
    for n in ('add', 'update'):
        p = sp.add_parser(n); p.add_argument('--pdf', required=True); p.add_argument('--slug', required=True)
        p.add_argument('--allow-errors', action='store_true')
        if n == 'add':
            p.add_argument('--name', required=True); p.add_argument('--short'); p.add_argument('--venue'); p.add_argument('--start', required=True)
            p.add_argument('--end', required=True); p.add_argument('--priority'); p.add_argument('--hidden', action='store_true'); p.add_argument('--openid', help='官方平台 openid（讓首頁自動清單標示已導入）'); p.add_argument('--hero', help='首頁/賽事頁橫幅圖（png）')
    sp.add_parser('list')
    p = sp.add_parser('watch'); p.add_argument('--openid', required=True)
    for n in ('archive', 'remove'):
        p = sp.add_parser(n); p.add_argument('--slug', required=True)
    a = ap.parse_args()
    reg = load_reg()
    if a.cmd == 'add': cmd_add(a)
    elif a.cmd == 'update': cmd_add(a, True)
    elif a.cmd == 'list':
        for e in reg['events']: print('%-12s %-9s %s~%s %s%s' % (e['slug'], status(e), e['start'], e['end'], e['name'], '  (hidden)' if e.get('hidden') else ''))
    elif a.cmd == 'watch':
        f = ROOT / 'discover_watch.json'
        j = json.loads(f.read_text('utf8')) if f.exists() else {'ids': []}
        if a.openid not in j['ids']: j['ids'].append(a.openid)
        f.write_text(json.dumps(j, ensure_ascii=False, indent=2), 'utf8'); print('已加入觀察清單：', a.openid)
    elif a.cmd == 'archive':
        for e in reg['events']:
            if e['slug'] == a.slug: e['archived'] = True
        save_reg(reg); print('已標記為已結束（仍可查詢）')
    elif a.cmd == 'remove':
        reg['events'] = [e for e in reg['events'] if e['slug'] != a.slug]; save_reg(reg); print('已自首頁移除')


if __name__ == '__main__':
    main()
