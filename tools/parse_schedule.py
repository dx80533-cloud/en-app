"""讀取主辦方賽程表 xlsx 的「場地分配表」，輸出 {'項目|場次': [日期, 時間, 場地]}。
用法：python3 parse_schedule.py 賽程表.xlsx [輸出.json] [工作表名稱，預設 場地分配表]
格式假設：A 欄有「12月4日（星期五）」之類的日期列，其後每列 A 欄為時間、B～K 欄為各場地（1～10）的場次，
場次寫法如「六女團 Q#12」「四男單 #5」。若新賽事格式不同，改這支檔案即可，其餘流程不變。"""
import openpyxl, re, sys, json, datetime, collections

RE_MATCH = re.compile(r'^([四五六][男女][團單雙])\s*(Q#|#)\s*(\d+)$')
RE_DAY = re.compile(r'^(\d{1,2})月(\d{1,2})日')


def parse(path, sheet='場地分配表'):
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb[sheet]
    sched, dup, odd, per_day = {}, [], [], collections.Counter()
    day = None
    for r in range(1, ws.max_row + 1):
        a = ws.cell(r, 1).value
        if isinstance(a, str):
            m = RE_DAY.match(a.strip())
            if m:
                day = '%d/%d' % (int(m.group(1)), int(m.group(2)))
                continue
        if isinstance(a, datetime.time) and day:
            t = '%02d:%02d' % (a.hour, a.minute)
            for c in range(2, 12):
                v = ws.cell(r, c).value
                if v in (None, ''):
                    continue
                s = str(v).strip()
                m = RE_MATCH.match(s)
                if not m:
                    odd.append((day, t, c - 1, s))
                    continue
                key = m.group(1) + '|' + m.group(2) + m.group(3)
                if key in sched:
                    dup.append((key, sched[key], [day, t, str(c - 1)]))
                sched[key] = [day, t, str(c - 1)]
                per_day[day] += 1
    return sched, {'duplicates': dup, 'unrecognized': odd, 'per_day': dict(per_day)}


if __name__ == '__main__':
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    sched, rep = parse(sys.argv[1], sys.argv[3] if len(sys.argv) > 3 else '場地分配表')
    print('場次', len(sched), '重複', len(rep['duplicates']), '無法辨識', len(rep['unrecognized']), rep['per_day'])
    out = sys.argv[2] if len(sys.argv) > 2 else 'schedule.json'
    json.dump(sched, open(out, 'w', encoding='utf-8'), ensure_ascii=False)
