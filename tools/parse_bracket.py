import openpyxl, re, json, sys, collections

SRC = sys.argv[1] if len(sys.argv) > 1 else None
wb = None

RE_MATCH = re.compile(r'^(Q#|#)(\d+)$')
RE_REF = re.compile(r'^(\d+)勝$')
RE_QL = re.compile(r'^Q(\d+)$')
RE_SEED = re.compile(r'\[([^\]]+)\]')
RE_BYE = re.compile(r'^Bye\s*(\d+)?$', re.I)
RE_INT = re.compile(r'^\d+$')

def cells_of(ws):
    d = {}
    for row in ws.iter_rows():
        for c in row:
            v = c.value
            if v is None:
                continue
            s = str(v).strip()
            if s == '':
                continue
            d[(c.row, c.column)] = s
    return d

def detect_slot_col(cells):
    cnt = collections.Counter()
    for (r, c), s in cells.items():
        if r >= 5 and RE_INT.match(s):
            cnt[c] += 1
    return cnt.most_common(1)[0][0]

GRADE = {'四': '四年級', '五': '五年級', '六': '六年級'}

def parse_sheet(ws, kind, phase):
    """kind: team/single/double. phase: Q or M.
    returns dict with slots, matches (nodes), labels"""
    cells = cells_of(ws)
    slotcol = detect_slot_col(cells)
    slots = {}   # row -> n  (keyed by row: the source has duplicate slot numbers)
    for (r, c), s in cells.items():
        if c == slotcol and r >= 5 and RE_INT.match(s):
            slots[r] = int(s)
    slot_rows = set(slots.keys())

    matches = {}  # no -> dict(row,col)
    refs = []     # (row,col,n)
    qlabels = {}  # row -> list of (col, k)
    finals = set()  # rows with '第一、二名'
    for (r, c), s in cells.items():
        m = RE_MATCH.match(s)
        if m:
            matches[int(m.group(2))] = {'row': r, 'col': c, 'no': int(m.group(2))}
            continue
        m = RE_REF.match(s)
        if m:
            refs.append((r, c, int(m.group(1))))
            continue
        m = RE_QL.match(s)
        if m and r not in slot_rows and c != slotcol:
            qlabels.setdefault(r, []).append((c, int(m.group(1))))
        if '第一、二名' in s:
            finals.add(r)

    # ---- slot entries
    entries = {}
    for r, n in sorted(slots.items()):
        rows = [r] + ([r - 1] if kind == 'double' else [])
        texts = []   # (row, col, text)
        seed = None
        qph = None
        bye = None
        for rr in rows:
            for (r2, c2), s in cells.items():
                if r2 != rr or c2 == slotcol:
                    continue
                if RE_MATCH.match(s) or RE_REF.match(s):
                    continue
                if RE_QL.match(s):
                    qph = int(RE_QL.match(s).group(1)); continue
                if re.match(r'^\[[^\]]+\]$', s):
                    seed = s.strip('[]'); continue
                if RE_BYE.match(s):
                    bye = s; continue
                if re.match(r'^\d{1,2}:\d{2}(:\d{2})?$', s) or re.match(r'^\d{1,2}/\d{1,2}$', s):
                    continue   # 新版籤表內的時間／日期欄，賽程以場地分配表為準
                if any(k in s for k in ('日期', '資格賽', '會內賽', '比賽地點', '第一、二名', '還有決賽')):
                    continue
                m = RE_SEED.search(s)
                if m:
                    seed = m.group(1)
                    s = RE_SEED.sub('', s).strip()
                if s:
                    texts.append((rr, c2, s))
        texts.sort(key=lambda t: (t[0], t[1]))
        e = {'n': n, 'row': r, 'seed': seed, 'q': qph, 'bye': bye}
        if kind == 'team':
            e['school'] = [t[2] for t in texts][:1]
            e['name'] = []
        else:
            # per row: school (left), player (right)
            byrow = collections.OrderedDict()
            for rr, cc, s in texts:
                byrow.setdefault(rr, []).append(s)
            schools, names = [], []
            for rr, lst in byrow.items():
                if len(lst) >= 2:
                    schools.append(lst[0]); names.append(lst[1])
                else:
                    # one text only: ambiguous -> treat as player name, no school
                    names.append(lst[0]); schools.append('')
            e['school'] = schools
            e['name'] = names
        entries[r] = e
    return dict(cells=cells, slotcol=slotcol, slots=slots, entries=entries,
                matches=matches, refs=refs, qlabels=qlabels, finals=finals)


def build_tree(P):
    """returns children map: match_no -> [childref, childref]; childref = ('s',n)|('m',no) """
    nodes = []  # dicts: type, row, col, id
    for r, n in P['slots'].items():
        nodes.append({'t': 's', 'id': r, 'row': r, 'col': -1, 'used': False})
    for no, m in P['matches'].items():
        nodes.append({'t': 'm', 'id': no, 'row': m['row'], 'col': m['col'], 'used': False})
    refmap = {}
    for r, c, n in P['refs']:
        refmap[(r, c)] = n
        nodes.append({'t': 'r', 'id': n, 'row': r, 'col': c, 'used': False})
        # target match counts as consumed through the ref
    for nd in nodes:
        if nd['t'] == 'r':
            for o in nodes:
                if o['t'] == 'm' and o['id'] == nd['id']:
                    o['used'] = True
    children = {}
    mnodes = sorted([n for n in nodes if n['t'] == 'm'], key=lambda x: (x['col'], x['row']))
    problems = []
    for mn in mnodes:
        above = [n for n in nodes if not n['used'] and n['col'] < mn['col'] and n['row'] < mn['row'] and not (n['t'] == 'm' and n['id'] == mn['id'])]
        below = [n for n in nodes if not n['used'] and n['col'] < mn['col'] and n['row'] > mn['row']]
        if not above or not below:
            problems.append(('missing feeder', mn['id'], bool(above), bool(below)))
            children[mn['id']] = None
            continue
        a = max(above, key=lambda n: (n['row'], n['col']))
        b = min(below, key=lambda n: (n['row'], -n['col']))
        a['used'] = True
        b['used'] = True
        def ref(n):
            if n['t'] == 's': return ('s', n['id'])
            return ('m', n['id'])  # for refs, id is the match no
        children[mn['id']] = [ref(a), ref(b)]
    unused = [n for n in nodes if not n['used'] and n['t'] != 'r']
    return children, problems, unused


KINDS = {'團': 'team', '單': 'single', '雙': 'double'}

def build():
    global wb
    wb = openpyxl.load_workbook(SRC, data_only=True)
    sheets = {}
    events = collections.OrderedDict()
    for ws in wb:
        name = ws.title
        m = re.match(r'^([四五六])([男女])([團單雙])(資格|會內)$', name)
        if not m:
            continue
        ev = name[:3]
        phase = 'Q' if name.endswith('資格') else 'M'
        sheets[(ev, phase)] = (ws, KINDS[name[2]])
        events.setdefault(ev, {'id': ev, 'grade': GRADE[name[0]], 'gender': name[1], 'type': name[2]})
    report = []
    out_entries = []
    out_matches = {}
    ev_list = []
    for ev, info in events.items():
        kind = KINDS[info['type']]
        # header counts
        ws0 = (sheets.get((ev, 'M')) or sheets.get((ev, 'Q')))[0]
        title = None
        for r in range(1, 5):
            for c in range(1, 12):
                v = ws0.cell(r, c).value
                if isinstance(v, str) and re.search(r'\d+\s*[人隊組]', v):
                    title = v.strip()
        mm = re.search(r'(\d+)\s*([人隊組])', title or '')
        info = dict(info)
        info['count'] = int(mm.group(1)) if mm else None
        info['unit'] = mm.group(2) if mm else ''
        info['title'] = re.sub(r'^\d+、', '', title.split('  ')[0]).strip() if title else ev
        P = {}
        T = {}
        for ph in ('Q', 'M'):
            if (ev, ph) in sheets:
                ws, k = sheets[(ev, ph)]
                P[ph] = parse_sheet(ws, k, ph)
                ch, probs, unused = build_tree(P[ph])
                T[ph] = ch
                report.append((ev, ph, len(P[ph]['slots']), len(P[ph]['matches']), probs[:3], len(unused)))
        # ---- global ids
        # entry ids
        eidx = {}
        for ph in P:
            for n, e in P[ph]['entries'].items():
                named = bool(e['name'] or e['school'])
                if named and not e['bye']:
                    eidx[(ph, n)] = len(out_entries)
                    out_entries.append({
                        'ev': ev, 'ph': ph, 'n': n, 'name': e['name'], 'school': e['school'],
                        'seed': e['seed'], 'start': None})
        # matches
        qfinal = {}  # k -> key
        if 'Q' in P:
            for r, lst in P['Q']['qlabels'].items():
                for c, k in lst:
                    # match in that row with the largest col
                    cand = [m for m in P['Q']['matches'].values() if m['row'] == r]
                    if cand:
                        qfinal[k] = 'Q#%d' % max(cand, key=lambda m: m['col'])['no']
        def key_of(ph, no):
            return ('Q#%d' % no) if ph == 'Q' else ('#%d' % no)
        def childref(ph, ref):
            t, i = ref
            if t == 'm':
                return ['m', key_of(ph, i)]
            e = P[ph]['entries'][i]
            if (ph, i) in eidx:
                return ['e', eidx[(ph, i)]]
            if e['q'] is not None and ph == 'M':
                k = e['q']
                if k in qfinal:
                    return ['m', qfinal[k]]
                return ['x', 'Q%d' % k]   # unknown qualifier
            return ['b']
        evm = {}
        for ph in P:
            for no, ch in T[ph].items():
                if ch is None:
                    continue
                key = key_of(ph, no)
                evm[key] = {'ev': ev, 'ph': ph, 'no': key, 'c': [childref(ph, ch[0]), childref(ph, ch[1])],
                            'row': P[ph]['matches'][no]['row'], 'col': P[ph]['matches'][no]['col']}
        for k, key in qfinal.items():
            evm[key]['qk'] = 'Q%d' % k
        # parent pointers
        for key, m in evm.items():
            for side, cr in enumerate(m['c']):
                if cr[0] == 'm' and cr[1] in evm:
                    evm[cr[1]]['p'] = [key, side]
        # entry start node: parent of entry
        for key, m in evm.items():
            for side, cr in enumerate(m['c']):
                if cr[0] == 'e':
                    out_entries[cr[1]]['start'] = [key, side]
        # rounds
        roots = [k for k, m in evm.items() if 'p' not in m]
        def depth(key):
            d = 0
            while 'p' in evm[key]:
                key = evm[key]['p'][0]; d += 1
            return d
        for key, m in evm.items():
            d = depth(key)
            m['d'] = d
        # label
        MAIN = {0: '決賽', 1: '準決賽', 2: '八強賽', 3: '16強賽', 4: '32強賽', 5: '64強賽', 6: '128強賽', 7: '256強賽'}
        # qualifying round index: col rank in the Q sheet
        if 'Q' in P:
            qcols = sorted(set(m['col'] for m in evm.values() if m['ph'] == 'Q'))
        for key, m in evm.items():
            if m['ph'] == 'M':
                # depth relative to the main final
                md = 0; kk = key
                while 'p' in evm[kk] and evm[evm[kk]['p'][0]]['ph'] == 'M':
                    kk = evm[kk]['p'][0]; md += 1
                m['rd'] = MAIN.get(md, '第%d輪' % (md))
                if md == 0:
                    m['fin'] = 1
            else:
                m['rd'] = '資格賽第%d輪' % (qcols.index(m['col']) + 1)
        for m in evm.values():
            m.pop('row'); m.pop('col')
        out_matches.update({ev + '|' + k: m for k, m in evm.items()})
        # fix start keys with event prefix handled later
        info['hasQ'] = 'Q' in P
        info['mainRoots'] = [k for k in roots]
        ev_list.append(info)
        report.append((ev, 'roots', roots[:8]))
    return ev_list, out_entries, out_matches, report

def to_data(ev_list, entries, matches):
    """raw → 網站使用的資料格式 D：{events, ent, mt}"""
    events = [{'id': e['id'], 'grade': e['grade'], 'gender': e['gender'], 'type': e['type'], 'title': e['title'],
               'n': e['count'], 'unit': e['unit'], 'hasQ': e['hasQ']} for e in ev_list]
    ent = [[e['ev'], e['ph'], e['n'], e['name'], e['school'], e['seed'], (e['start'] or [None, None])[0], (e['start'] or [None, None])[1]] for e in entries]
    mt = {}
    for k, m in matches.items():
        o = {'c': m['c'], 'rd': m['rd']}
        if 'p' in m: o['p'] = m['p']
        if 'qk' in m: o['qk'] = m['qk']
        if m.get('fin'): o['f'] = 1
        mt[k] = o
    return {'events': events, 'ent': ent, 'mt': mt}


if __name__ == '__main__':
    if not SRC:
        sys.exit('用法：python3 parse_bracket.py 賽程表.xlsx [輸出.json]')
    ev_list, entries, matches, report = build()
    for r in report:
        print(r)
    out = sys.argv[2] if len(sys.argv) > 2 else 'bracket_data.json'
    json.dump(to_data(ev_list, entries, matches), open(out, 'w', encoding='utf-8'), ensure_ascii=False)
    print('已輸出', out)
