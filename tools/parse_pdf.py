#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通用賽事 PDF 解析器（mylivescore 風格：場次時間表＋三/四角預賽組別頁＋決賽單淘汰籤表）。

用法： parse_pdf.py <賽程.pdf> [輸出.json]
輸出統一格式（見 docs 區段 DATA MODEL），並附 report（驗證結果）。

DATA MODEL
  {fmt:'rr+ko', title, venue, dates:[..], timetable:{evName:{no:[date,time,court]}},
   events:[{id,title,kind:'single|double|team', n, adv, groups:[G], ko:K|null}]}
  G = {id:'A', type:'tri|quad', v:[{p:'A1',names:[],schools:[],seed:''}], m:[{no,a:'A1',b:'A2',date,time,court,sc:[]}]}
  K = {size, slots:[{s:1,bye:false,label:'',seed:''}], m:[{no,r,k,date,time,court,c:[ref,ref]}]}
       ref = ['s',slot] | ['m',r,k]；沒有場次號的節點＝輪空晉級（其下必有輪空）。
"""
import sys, re, json, math, collections
import pdfplumber

TAG = re.compile(r'^[【\[](\d+)[】\]]$')
VLAB = re.compile(r'^([A-Z]{1,2})(\d)$')
DATE = re.compile(r'^(\d{1,2})/(\d{1,2})$')
TIME = re.compile(r'^(\d{1,2}):(\d{2})$')
SCORE = re.compile(r'^\d{1,2}$')


def words_of(page):
    return page.extract_words(x_tolerance=1.5, y_tolerance=2, extra_attrs=['size'])


def header(ws):
    """回傳 (項目名稱, 籤數, 取N名)。"""
    title = n = adv = None
    for w in ws:
        m = re.match(r'^共(\d+)籤$', w['text'])
        if m and w['top'] < 70:
            n = int(m.group(1)); row = w['top']
            t = [x for x in ws if abs(x['top'] - row) < 4 and x['x0'] < w['x0'] and x['x0'] > 150]
            title = ''.join(x['text'] for x in sorted(t, key=lambda z: z['x0']))
        m = re.match(r'^取(\d+)名$', w['text'])
        if m and w['top'] < 70:
            adv = int(m.group(1))
    return title, n, adv


def kind_of(title):
    if '團' in title: return 'team'
    if '雙' in title: return 'double'
    return 'single'


def cluster_lines(wl):
    """把字詞依 y 聚成行，每行依 x 排序。"""
    wl = sorted(wl, key=lambda w: (w['top'], w['x0']))
    lines = []
    for w in wl:
        if lines and abs(lines[-1][0] - w['top']) < 4:
            lines[-1][1].append(w)
        else:
            lines.append([w['top'], [w]])
    return [sorted(l[1], key=lambda z: z['x0']) for l in lines]


def person_from_lines(lines, kind):
    names, schools, seed = [], [], ''
    for l in lines:
        toks = []
        for w in l:
            t = w['text']
            if t.startswith('*') and t[1:].isdigit():
                seed = t[1:]; continue
            toks.append(t)
        if not toks: continue
        if kind == 'team':
            schools.append(''.join(toks))
        else:
            names.append(toks[0]); schools.append(''.join(toks[1:]))
    return names, schools, seed


# ---------------------------------------------------------------- 場次時間表
def parse_timetable(page, tt, info):
    ws = words_of(page)
    txt = ' '.join(w['text'] for w in ws)
    mc = re.search(r'Court\s*(\d+)\s*~\s*Court\s*(\d+)', txt)
    nc = int(mc.group(2)) if mc else 8
    cells = []; date = None
    for r in cluster_lines(ws):
        rt = ' '.join(w['text'] for w in r)
        md = re.search(r'(\d+)年(\d+)月(\d+)日', rt)
        if md:
            date = '%d/%d' % (int(md.group(2)), int(md.group(3)))
            info.setdefault('dates', [])
            if date not in info['dates']: info['dates'].append(date)
            mv = re.search(r'\d+日\([一二三四五六日]\)\s*(\S+)', rt)
            if mv and not info.get('venue'): info['venue'] = mv.group(1)
            continue
        if date and TIME.match(r[0]['text']):
            for w in r[1:]:
                mm = re.match(r'^(.+?)\[(\d+)\]$', w['text'])
                if mm: cells.append((date, r[0]['text'].zfill(5), mm.group(1), int(mm.group(2)), (w['x0'] + w['x1']) / 2))
    if not cells: return
    xs = sorted(c[4] for c in cells)
    gaps = sorted(range(1, len(xs)), key=lambda i: xs[i] - xs[i - 1], reverse=True)[:nc - 1]
    cuts = sorted(xs[i] for i in gaps)
    for date, t, ev, no, x in cells:
        tt.setdefault(ev, {})[no] = [date, t, 1 + sum(1 for c in cuts if x >= c)]


# ---------------------------------------------------------------- 預賽組別頁
def parse_groups(page, kind, adv):
    ws = words_of(page)
    labs = []
    for w in ws:
        m = VLAB.match(w['text'])
        if m and w['size'] < 14: labs.append((m.group(1), int(m.group(2)), w))
    by = collections.OrderedDict()
    for g, i, w in labs: by.setdefault(g, {})[i] = w
    tags = []
    for w in ws:
        if TAG.match(w['text']):
            dt = tm = None
            for x in ws:
                if 4 < x['top'] - w['top'] < 20 and w['x0'] - 22 < x['x0'] < w['x1'] + 28:
                    if DATE.match(x['text']): dt = x['text']
                    elif TIME.match(x['text']): tm = x['text'].zfill(5)
            tags.append({'no': int(w['text'][1:-1]), 'cx': (w['x0'] + w['x1']) / 2, 'cy': w['top'], 'date': dt, 'time': tm})
    groups = []
    for g, vs in by.items():
        n = len(vs)
        if n not in (2, 3, 4):
            groups.append({'id': g, 'bad': 'vertices=%d' % n}); continue
        cx = sum((w['x0'] + w['x1']) / 2 for w in vs.values()) / n
        cy = (min(w['top'] for w in vs.values()) + max(w['top'] for w in vs.values())) / 2
        G = {'id': g, 'type': {2: 'duo', 3: 'tri', 4: 'quad'}[n], 'v': [], 'm': [], '_cx': cx, '_cy': cy}
        for i in sorted(vs):
            w = vs[i]
            top = (i == 1) if n == 3 else (i in (1, 4))
            left = (w['x0'] + w['x1']) / 2 < cx
            if n == 2:
                box = lambda x, left=left: (w['top'] + 8 < x['top'] < w['top'] + 40) and ((x['x1'] <= cx + 6) if left else (x['x0'] >= cx - 6))
            elif n == 3:
                if i == 1: box = lambda x: x['x0'] > w['x1'] + 2 and w['top'] - 5 < x['top'] < w['top'] + 28 and x['x0'] < w['x1'] + 190
                else:
                    box = lambda x, left=left: (w['top'] + 8 < x['top'] < w['top'] + 40) and ((x['x1'] <= cx + 6) if left else (x['x0'] >= cx - 6))
            else:
                if top: box = lambda x, left=left: (w['top'] - 42 < x['top'] < w['top'] - 8) and ((x['x1'] <= cx + 6) if left else (x['x0'] >= cx - 6))
                else: box = lambda x, left=left: (w['top'] + 8 < x['top'] < w['top'] + 40) and ((x['x1'] <= cx + 6) if left else (x['x0'] >= cx - 6))
            cand = [x for x in ws if box(x) and not TAG.match(x['text']) and not DATE.match(x['text']) and not TIME.match(x['text'])
                    and not VLAB.match(x['text']) and not re.match(r'^[A-Z]{1,2}$', x['text']) and x['size'] < 14 and abs((x['x0'] + x['x1']) / 2 - cx) < 175]
            names, schools, seed = person_from_lines(cluster_lines(cand), kind)
            G['v'].append({'p': '%s%d' % (g, i), 'names': names, 'schools': schools, 'seed': seed})
        groups.append(G)
    # 場次 → 最近的組別
    for t in tags:
        best = None
        for G in groups:
            if 'bad' in G: continue
            d = math.hypot(t['cx'] - G['_cx'], (t['cy'] + 8 - G['_cy']) * 0.8)
            if best is None or d < best[0]: best = (d, G)
        if not best: continue
        G = best[1]; dx = t['cx'] - G['_cx']; dy = t['cy'] + 6 - G['_cy']
        ids = [v['p'] for v in G['v']]
        pair = None
        if G['type'] == 'duo':
            pair = (1, 2)
        elif G['type'] == 'tri':
            if dy > 28 and abs(dx) < 35: pair = (2, 3)
            elif dx < 0: pair = (1, 2)
            else: pair = (1, 3)
        else:
            if dy < -28 and abs(dx) < 40: pair = (1, 4)
            elif dy > 28 and abs(dx) < 40: pair = (2, 3)
            elif abs(dx) < 45 and abs(dy) <= 28: pair = (1, 3) if dx < 0 else (4, 2)
            elif dx < 0: pair = (1, 2)
            else: pair = (4, 3)
        G['m'].append({'no': t['no'], 'a': '%s%d' % (G['id'], pair[0]), 'b': '%s%d' % (G['id'], pair[1]), 'date': t['date'], 'time': t['time']})
    for G in groups:
        G.pop('_cx', None); G.pop('_cy', None)
        if 'm' in G: G['m'].sort(key=lambda m: m['no'])
    return groups


# ---------------------------------------------------------------- 決賽籤表頁
def parse_ko(pages):
    """決賽籤表可能跨多頁（上下疊接）。以各頁 slot 號碼接續、並把 y 座標接成全域座標。"""
    P = []  # 每頁：(ws, slotwords)
    cnt = 0
    for page in pages:
        ws = words_of(page)
        sl = []
        for w in sorted([w for w in ws if w['x0'] < 90 and re.match(r'^\d{1,3}$', w['text']) and w['top'] > 80], key=lambda w: w['top']):
            if int(w['text']) == cnt + 1: sl.append(w); cnt += 1
        P.append((ws, sl))
    N = cnt
    labelled = False
    if N == 0:   # 無數字籤位：以「A1/B2」之類的組別名次標籤直接帶入
        cnt = 0; P = []
        for page in pages:
            ws = words_of(page)
            sl = sorted([w for w in ws if w['x0'] < 90 and re.match(r'^[A-Z]{1,2}\d$', w['text']) and w['top'] > 80], key=lambda w: w['top'])
            cnt += len(sl); P.append((ws, sl))
        N = cnt; labelled = True
    if N < 2: return None
    if N & (N - 1): return {'bad': 'slots=%d' % N}
    R = int(math.log2(N))
    gaps = []
    for ws, sl in P:
        for a, b in zip(sl, sl[1:]):
            if (labelled and True) or int(a['text']) % 2 == 0: gaps.append(b['top'] - a['top'])
    g = sorted(gaps)[len(gaps) // 2] if gaps else 28
    K = {'size': N, 'slots': [], 'm': []}
    off = 0; prev_last = None; offs = []
    for ws, sl in P:
        if sl:
            if prev_last is not None: off = prev_last + g - sl[0]['top']
            prev_last = sl[-1]['top'] + off
        offs.append(off)
    ey = {}
    for (ws, sl), off in zip(P, offs):
        for wi, w in enumerate(sl):
            s_ = int(w['text']) if not labelled else len(K['slots']) + 1
            lab = [x for x in ws if w['x1'] - 1 < x['x0'] < 230 and w['top'] - 18 < x['top'] < w['top'] + 6 and x is not w and not TAG.match(x['text'])
                   and not DATE.match(x['text']) and not TIME.match(x['text'])]
            seed = ''
            for x in ws:
                if x['x1'] < 66 and x['text'].startswith('*') and abs(x['top'] - w['top']) < 8 and x['text'][1:].isdigit(): seed = x['text'][1:]
            txt = ' '.join(x['text'] for x in sorted(lab, key=lambda z: z['x0']))
            if labelled: txt = w['text']
            K['slots'].append({'s': s_, 'bye': txt.startswith('bye'), 'label': '' if txt.startswith('bye') else txt, 'seed': seed, 'ref': labelled})
            ey[('s', s_)] = w['top'] + off + 4
    for r in range(1, R + 1):
        for k in range(N >> r):
            a = ey[('s', 2 * k + 1)] if r == 1 else ey[('n', r - 1, 2 * k)]
            b = ey[('s', 2 * k + 2)] if r == 1 else ey[('n', r - 1, 2 * k + 1)]
            ey[('n', r, k)] = (a + b) / 2
    tags = []
    for (ws, sl), off in zip(P, offs):
        for w in ws:
            if TAG.match(w['text']) and w['top'] > 80:
                dt = tm = None
                for x in ws:
                    if 4 < x['top'] - w['top'] < 20 and w['x0'] - 25 < x['x0'] < w['x1'] + 30:
                        if DATE.match(x['text']): dt = x['text']
                        elif TIME.match(x['text']): tm = x['text'].zfill(5)
                tags.append({'no': int(w['text'][1:-1]), 'x': w['x0'], 'y': w['top'] + 6 + off, 'date': dt, 'time': tm})
    byes = {sl_['s'] for sl_ in K['slots'] if sl_['bye']}
    real = {}
    def live(ref):
        if ref[0] == 's': return ref[1] not in byes
        return real[(ref[1], ref[2])] or any(live(c) for c in kids[(ref[1], ref[2])])
    kids = {}
    for r in range(1, R + 1):
        for k in range(N >> r):
            c = [['s', 2 * k + 1], ['s', 2 * k + 2]] if r == 1 else [['m', r - 1, 2 * k], ['m', r - 1, 2 * k + 1]]
            kids[(r, k)] = c
            real[(r, k)] = live(c[0]) and live(c[1])
    used = {}
    for t in sorted(tags, key=lambda t: t['x']):
        cand = sorted((abs(ey[('n', r, k)] - t['y']), r, k) for r in range(1, R + 1) for k in range(N >> r) if ('n', r, k) not in used and real[(r, k)])
        if not cand: continue
        best = [c for c in cand if c[0] <= cand[0][0] + 3]
        d, r, k = min(best, key=lambda c: c[1])
        used[('n', r, k)] = t
    for r in range(1, R + 1):
        for k in range(N >> r):
            t = used.get(('n', r, k))
            c = [['s', 2 * k + 1], ['s', 2 * k + 2]] if r == 1 else [['m', r - 1, 2 * k], ['m', r - 1, 2 * k + 1]]
            K['m'].append({'r': r, 'k': k, 'no': t['no'] if t else None, 'date': t['date'] if t else None, 'time': t['time'] if t else None, 'c': c})
    return K


# ---------------------------------------------------------------- 主流程
def parse(path):
    pdf = pdfplumber.open(path)
    info = {'fmt': 'rr+ko', 'title': '', 'venue': '', 'dates': []}
    tt = {}
    events = collections.OrderedDict()
    pagelog = []
    for pi, page in enumerate(pdf.pages):
        ws = words_of(page)
        txt = ' '.join(w['text'] for w in ws)
        if not info['title']:
            top = [w for w in ws if w['top'] < 30]
            info['title'] = ''.join(w['text'] for w in sorted(top, key=lambda z: z['x0']) if not re.match(r'^\d+$', w['text']) or len(w['text']) > 3)
        if '場次時間表' in txt:
            parse_timetable(page, tt, info); pagelog.append((pi + 1, 'timetable')); continue
        title, n, adv = header(ws)
        isko = False
        if not title:
            anc = next((w for w in ws if re.match(r'^取\d+名$', w['text']) and w['top'] < 90), None)
            row = [w for w in ws if anc and abs(w['top'] - anc['top']) < 6 and w['x0'] > 150 and not re.match(r'^取\d+名$', w['text'])]
            title = ''.join(w['text'] for w in sorted(row, key=lambda z: z['x0']))
            adv = next((int(m.group(1)) for m in (re.match(r'^取(\d+)名$', w['text']) for w in ws) if m), None)
            isko = bool(title)
        if not title: pagelog.append((pi + 1, 'skip')); continue
        ev = events.setdefault(title, {'id': 'e%d' % (len(events) + 1), 'title': title, 'kind': kind_of(title), 'n': n, 'adv': adv, 'groups': [], 'ko': None})
        if isko:
            rl = next((w['text'] for w in ws if w['text'].startswith('決賽：')), None)
            if rl and not ev.get('rule'): ev['rule'] = rl[3:].rstrip('。')
            ev.setdefault('_kop', []).append(page); pagelog.append((pi + 1, 'ko:' + title))
        else:
            gs = parse_groups(page, ev['kind'], adv)
            ev['groups'].extend(gs); pagelog.append((pi + 1, 'groups:%s:%d' % (title, len(gs))))
    for ev in events.values():
        if '_kop' in ev: ev['ko'] = parse_ko(ev.pop('_kop'))
    info['timetable'] = tt
    info['events'] = list(events.values())
    info['pages'] = pagelog
    map_timetable(info)
    info['report'] = validate(info)
    return info


def tt_rule(title):
    t = title.replace('組', '')
    for a, b in (('女單', '女子單打'), ('男單', '男子單打'), ('女雙', '女子雙打'), ('男雙', '男子雙打'), ('混雙', '混合雙打')):
        t = t.replace(a, b)
    return t


def map_timetable(info):
    """用場次號＋日期時間一致程度，把「組別頁項目名稱」對應到「時間表項目名稱」，並填入場地。"""
    tt = info['timetable']
    info['evmap'] = {}
    for ev in info['events']:
        mine = {}
        for G in ev['groups']:
            for m in G.get('m', []): mine[m['no']] = (m['date'], m['time'])
        if ev['ko']:
            for m in ev['ko'].get('m', []):
                if m['no']: mine[m['no']] = (m['date'], m['time'])
        best = None
        for name, d in tt.items():
            common = [n for n in mine if n in d]
            if not common: continue
            ok = sum(1 for n in common if (d[n][0], d[n][1]) == tuple(mine[n]))
            score = ok / max(len(mine), 1)
            if best is None or score > best[0]: best = (score, name, ok, len(common), len(mine))
        rule = tt_rule(ev['title'])
        if rule in tt:
            ok = sum(1 for n in mine if n in tt[rule] and tuple(tt[rule][n][:2]) == tuple(mine[n]))
            best = (ok / max(len(mine), 1), rule, ok, len(mine), len(mine))
        if best and best[0] >= 0.8:
            ev['tt'] = best[1]; info['evmap'][ev['title']] = {'tt': best[1], 'agree': best[2], 'of': best[4]}
            d = tt[best[1]]
            for G in ev['groups']:
                for m in G.get('m', []):
                    if m['no'] in d: m['court'] = d[m['no']][2]
            if ev['ko']:
                for m in ev['ko'].get('m', []):
                    if m['no'] and m['no'] in d: m['court'] = d[m['no']][2]
        else:
            info['evmap'][ev['title']] = {'tt': None, 'agree': best[2] if best else 0, 'of': len(mine)}


def validate(info):
    errs, warns, stat = [], [], collections.Counter()
    for ev in info['events']:
        t = ev['title']
        ents = 0; nm = 0
        for G in ev['groups']:
            if 'bad' in G: errs.append('%s 組%s：%s' % (t, G['id'], G['bad'])); continue
            stat['groups'] += 1
            ents += len(G['v'])
            need = {'duo': 1, 'tri': 3, 'quad': 6}[G['type']]
            if len(G['m']) != need: errs.append('%s 組%s：場次數 %d（應為 %d）' % (t, G['id'], len(G['m']), need))
            pairs = set(tuple(sorted((m['a'], m['b']))) for m in G['m'])
            if len(pairs) != len(G['m']): errs.append('%s 組%s：對戰組合重複' % (t, G['id']))
            for v in G['v']:
                if not v['names'] and not v['schools']: warns.append('%s %s：空缺（可能輪空）' % (t, v['p']))
                if ev['kind'] == 'double' and len(v['names']) != 2: warns.append('%s %s：雙打人數 %d' % (t, v['p'], len(v['names'])))
                if ev['kind'] == 'single' and len(v['names']) != 1 and (v['names'] or v['schools']): warns.append('%s %s：單打人數 %d' % (t, v['p'], len(v['names'])))
            for m in G['m']:
                nm += 1
                if not m['date'] or not m['time']: errs.append('%s 場次%d：缺日期時間' % (t, m['no']))
        if ev['n'] and ents != ev['n']: warns.append('%s：籤數 %s ≠ 解析隊伍數 %d（可能含輪空或解析缺漏）' % (t, ev['n'], ents))
        K = ev['ko']
        if K is None: warns.append('%s：沒有決賽籤表頁' % t)
        elif 'bad' in K: errs.append('%s 決賽：%s' % (t, K['bad']))
        else:
            stat['ko'] += 1
            byes = {s['s'] for s in K['slots'] if s['bye']}
            nos = [m['no'] for m in K['m'] if m['no']]
            if len(nos) != len(set(nos)): errs.append('%s 決賽：場次號重複' % t)
            roots = [m for m in K['m'] if m['r'] == max(x['r'] for x in K['m'])]
            if not roots[0]['no']: errs.append('%s 決賽：缺冠軍戰場次' % t)
            idx = {(m['r'], m['k']): m for m in K['m']}
            def live(ref):  # 該分支是否有實際選手/組別
                if ref[0] == 's': return ref[1] not in byes
                m = idx[(ref[1], ref[2])]
                return bool(m['no']) or any(live(c) for c in m['c'])
            for m in K['m']:
                a, b = (live(c) for c in m['c'])
                if m['no'] and not (a and b): warns.append('%s 決賽場次%d：有場次號但一側為輪空' % (t, m['no']))
                if not m['no'] and a and b: errs.append('%s 決賽：節點 r%dk%d 兩側皆有人卻沒有場次號' % (t, m['r'], m['k']))
            for r in range(1, 12):
                rs = sorted((x['k'], x['no']) for x in K['m'] if x['r'] == r and x['no'])
                if [n for _, n in rs] != sorted(n for _, n in rs): warns.append('%s 決賽第%d輪場次號與位置順序不一致' % (t, r))
            # 預賽取名人數 vs 籤位數
            adv_total = sum(2 if G['type'] == 'quad' else 1 for G in ev['groups'] if 'bad' not in G)
            live_slots = K['size'] - len(byes)
            if adv_total != live_slots and adv_total and not any(x.get('ref') for x in K['slots']): warns.append('%s：預賽晉級人數 %d ≠ 決賽非輪空籤位 %d' % (t, adv_total, live_slots))
        if ev['groups'] and not ev.get('tt') and info['timetable']:
            warns.append('%s：無法對應到場次時間表（場地未知）' % t)
    stat['events'] = len(info['events'])
    return {'errors': errs, 'warnings': warns, 'stat': dict(stat)}


if __name__ == '__main__':
    out = parse(sys.argv[1])
    if len(sys.argv) > 2: json.dump(out, open(sys.argv[2], 'w'), ensure_ascii=False)
    r = out['report']
    print('events', r['stat'].get('events'), 'groups', r['stat'].get('groups'), 'ko', r['stat'].get('ko'))
    print('errors', len(r['errors']), 'warnings', len(r['warnings']))
    for e in r['errors'][:25]: print('E', e)
    for e in r['warnings'][:25]: print('W', e)
