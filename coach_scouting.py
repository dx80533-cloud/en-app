"""Roster-grounded scouting; no inferred identities or fictional lineup."""
import json,re,unicodedata,threading,datetime,math,time
from pathlib import Path
ROOT=Path(__file__).resolve().parent
ROSTERS=json.loads((ROOT/'coach_rosters.json').read_text(encoding='utf-8'))
SRC=json.loads((ROOT/'coach_individual_source.json').read_text(encoding='utf-8'))
LOCK=threading.Lock();LIVE={};LAST=None;ERROR='';ATTEMPT=0;RUNNING=False
def norm(s):return re.sub(r'\s+','',unicodedata.normalize('NFKC',str(s or ''))).lower()
def name(s):return norm(re.sub(r'\[.*?\]','',str(s)))
def school(s):
    s=norm(s);s=re.sub(r'[abcde]$','',s)
    return s.replace('新竹市立光華國中','新竹市光華國中').replace('台','臺')
# User-confirmed alias is exact to team B; do not extend to teams A/C.
def roster_school(team):
    return {school(team)} | ({school('光明國中')} if norm(team)==norm('土銀大毅光明B') else set())
def prefix(cat):return ('高' if cat.startswith('高中') else '國')+('女' if '女' in cat else '男')
def stamp(s):return str(s.get('date',''))+'T'+str(s.get('time') or '23:59')
def schedule(raw):
    if isinstance(raw,list):return raw
    if isinstance(raw,dict):return raw.get('schedule') or raw.get('result',{}).get('schedule') or []
    return []
def winner(s):return s.get('winner') if s.get('winner') in ['A','B'] else None

def sync(fetch):
    global LAST,ERROR
    try:
        raw=fetch(b'{"api":"matches","Matchno":"299324"}');rs=schedule(json.loads(raw))
        if not rs:raise ValueError('empty')
        with LOCK:
            for x in rs:
                if isinstance(x,dict) and x.get('groupName') and winner(x) and not x.get('abstain'):LIVE[x['groupName']]=x
            LAST=datetime.datetime.now(datetime.timezone.utc).isoformat();ERROR=''
        return {'ok':True,'updatedAt':LAST,'completedRecords':len(LIVE)}
    except Exception:
        ERROR='個人賽同步失敗，保留既有結果。';return {'ok':False,'error':ERROR}

def trigger_sync(fetch):
    global ATTEMPT,RUNNING
    with LOCK:
        if RUNNING or time.time()-ATTEMPT<180:return {'ok':True,'running':RUNNING,'error':ERROR}
        ATTEMPT=time.time();RUNNING=True
    def run():
        global RUNNING
        try:sync(fetch)
        finally:RUNNING=False
    threading.Thread(target=run,daemon=True).start()
    return {'ok':True,'running':True}

def all_results(cutoff):
    # ARCH contains historical completed results; blank schedule never clears them.
    merged={}
    for s in SRC['ARCH']+SRC['SNAP']+list(LIVE.values()):
        if s.get('groupName') and winner(s) and not s.get('abstain') and stamp(s)<=cutoff:merged[s['groupName']]=s
    return list(merged.values())

def participant_names(s,side):
    parts=[s.get('player'+side,'')]
    for score in s.get('ScoreList',[])[:1]:
        for g in score.get('scoreinfo',[])[:1]:parts.append(g.get('member'+side,''))
    names=[]
    for p in parts:
        for n in re.split(r'[/／\-－]',str(p)):
            n=name(n)
            if n and n not in names:names.append(n)
    return tuple(sorted(names))

def tier(w,n):
    if n<2:return {'level':None,'samples':n,'wins':w,'reason':'已知有效完賽不足 2 場，暫不評級。'}
    rate=(w+2.5)/(n+5);return {'level':1+sum(rate>=v for v in [.35,.45,.55,.65]),'samples':n,'wins':w,'reason':f'已知 {w}/{n} 勝；平滑勝率 {rate:.1%}，未校正對手強度，低可信度。'}

def scouting(data,cutoff=None):
    if cutoff:
        datetime.datetime.strptime(cutoff,'%Y-%m-%dT%H:%M')
    else:cutoff=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%dT%H:%M')
    results=all_results(cutoff);teams=[];counts={'matched':0,'pending':0,'absent':0}
    # Build event slot records: only exact full singles/pair names can obtain a score.
    entries=[]
    for event,e in SRC['D'].items():
        if '混' in event:continue
        for slot in e['slots']:
            if slot[0]!='p':continue
            ns=tuple(sorted(name(x) for x in slot[1]));records=[]
            for s in results:
                if not s['groupName'].startswith(event+('資格賽' if '資格賽' in s['groupName'] else '會內賽')):continue
                for side in ['A','B']:
                    if participant_names(s,side)!=ns:continue
                    rs=school(s.get('team'+side,''));ss=school(slot[2])
                    if rs and ss and rs!=ss:continue
                    records.append({'match':s['groupName'],'at':stamp(s),'won':s['winner']==side,'opponent':s.get('player'+('B' if side=='A' else 'A'),''),'source':'個人賽官方介面／原包結果備份'})
            entries.append({'event':event,'names':ns,'players':[re.sub(r'\[.*?\]','',str(x)).strip() for x in slot[1]],'school':slot[2],'records':records,'type':'singles' if '單' in event else 'doubles'})
    for x in data.get('individuals',[]):
        if x['date']+'T23:59'>cutoff or '混' in x['event']:continue
        schools={school(p['school']) for p in x['players']}
        if len(schools)!=1:continue
        entries.append({'event':x['event'],'names':tuple(sorted(name(p['name']) for p in x['players'])),'players':[p['name'] for p in x['players']],'school':x['players'][0]['school'],'records':[],'type':x['type'],'rank':x.get('rank'),'result':x['result'],'source':x['source']})
    for t in ROSTERS:
        pre=prefix(t['category']);prs=[];single_levels=[];pairs=[];tnames={name(p['name']) for p in t['players']}
        for p in t['players']:
            candidates=[e for e in entries if e['event'].startswith(pre) and name(p['name']) in e['names']]
            good=[e for e in candidates if school(e['school']) in roster_school(t['name'])]
            owners=[o for o in ROSTERS if o['category']==t['category'] and roster_school(o['name']) & roster_school(t['name']) and any(name(v['name'])==name(p['name']) for v in o['players'])]
            if len(owners)>1:good=[]
            pending=[e for e in candidates if e not in good]
            status='已對照姓名與隊伍' if good else '隊伍名稱不符，待確認' if pending else '個人賽名單未找到'
            counts['matched' if good else 'pending' if pending else 'absent']+=1
            ss=[r for e in good if e['type']=='singles' for r in e['records']];unique={r['match']:r for r in ss};ss=list(unique.values());rating=tier(sum(r['won'] for r in ss),len(ss))
            ranks=[e['rank'] for e in good if e['type']=='singles' and e.get('rank')]
            if rating['level'] is None and ranks:
                rank=min(ranks);rating={'level':5 if rank==1 else 4 if rank<=4 else 3 if rank<=16 else 2,'samples':0,'wins':0,'reason':f'已核對個人賽名次 {rank} 初評，低可信度；非團體單打實績。'}
            if rating['level'] is not None:single_levels.append(rating['level'])
            prs.append({**p,'status':status,'entries':good,'pending':pending,'singlesRating':rating})
        for e in entries:
            if e['type']=='doubles' and e['event'].startswith(pre) and school(e['school']) in roster_school(t['name']) and set(e['names']).issubset(tnames):
                rr={x['match']:x for x in e['records']};rr=list(rr.values());pairs.append({'players':e['players'],'rating':tier(sum(x['won'] for x in rr),len(rr)),'records':rr})
        for pair in pairs:
            ranks=[e['rank'] for e in entries if e.get('rank') and e['type']=='doubles' and e['event'].startswith(pre) and school(e['school']) in roster_school(t['name']) and set(e['names'])=={name(n) for n in pair['players']}]
            if pair['rating']['level'] is None and ranks:
                rank=min(ranks);pair['rating']={'level':5 if rank==1 else 4 if rank<=4 else 3 if rank<=16 else 2,'samples':0,'wins':0,'reason':f'同搭檔已核對個人雙打名次 {rank} 初評，低可信度。'}
        # De-duplicate the same pair if the verified import also lists it.
        pairs=list({tuple(sorted(name(n) for n in p['players'])):p for p in pairs}.values())
        ds=[x['rating']['level'] for x in pairs if x['rating']['level'] is not None]
        avg=lambda vs:math.floor(sum(vs)/len(vs)+.5) if vs else None
        coverage=sum(bool(p['entries']) for p in prs)/len(prs) if prs else 0
        # This is a roster reference, NOT a forecast of a particular five-point lineup.
        overall=avg(single_levels+ds) if coverage>=.5 and single_levels and ds else None
        habits={};seqs={};history=[]
        for m in sorted(data['matches'],key=lambda x:x['playedAt']):
            if m['playedAt']>cutoff or m['category']!=t['category'] or t['name'] not in [m['teamA'],m['teamB']]:continue
            side='A' if m['teamA']==t['name'] else 'B';seq=[]
            for pt in sorted(m['points'],key=lambda p:p['order']):
                ps=pt['players'+side];ids=tuple(sorted(v['id'] for v in ps));k=(pt['type'],ids)
                h=habits.setdefault(k,{'type':pt['type'],'players':[v['name'] for v in ps],'appearances':0,'orders':{}});h['appearances']+=1;order=str(pt['order']);h['orders'][order]=h['orders'].get(order,0)+1
                seq.append(str(pt['order'])+('單：' if pt['type']=='singles' else '雙：')+'/'.join(v['name'] for v in ps))
            signature=' → '.join(seq)
            if signature:seqs[signature]=seqs.get(signature,0)+1
            history.append({'id':m['id'],'playedAt':m['playedAt'],'opponent':m['teamB' if side=='A' else 'teamA'],'sequence':seq,'source':m['source']})
        opponents=[x['id'] for x in ROSTERS if x['category']==t['category'] and t['group'] is not None and x['group']==t['group'] and x['id']!=t['id']]
        teams.append({'id':t['id'],'team':t['name'],'category':t['category'],'group':t['group'],'stage':t['stage'],'opponents':opponents,'players':prs,'doublesPairs':pairs,'ratings':{'singles':avg(single_levels),'doubles':avg(ds),'team':overall},'coverage':round(coverage*100),'habit':{'samples':len(history),'units':list(habits.values()),'sequences':[{'sequence':k,'count':v} for k,v in seqs.items()],'history':history,'note':'報名次序不是排點。僅列已公開並匯入的排點；單場不足判斷教練習慣。'}})
    return {'teams':teams,'cutoff':cutoff,'counts':counts,'updatedAt':LAST,'syncRunning':RUNNING,'error':ERROR,'sourceNote':'名單：1027種子序；分組：1029抽籤表。個人賽初始結果僅沿用原包 463 場備份，可能不完整；可按同步更新。無賽果不代表落敗。'}
