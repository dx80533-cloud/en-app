"""Authenticated coach analysis. Standard library only."""
import os,json,time,secrets,hashlib,hmac,threading,math
from pathlib import Path
from http.cookies import SimpleCookie
ROOT=Path(__file__).resolve().parent
USER=os.environ.get('COACH_USERNAME','KMchampion')
SALT=b'badminton-coach-v1'
DEFAULT_HASH=bytes.fromhex('d7d1f4af9474b4be2f31f47cf0c23dd56f41d03195977aac846028047d6e5cd9')
PASSWORD_HASH=hashlib.pbkdf2_hmac('sha256',os.environ['COACH_PASSWORD'].encode(),SALT,200000) if os.environ.get('COACH_PASSWORD') else DEFAULT_HASH
PATH=Path(os.environ.get('COACH_DATA_FILE',str(ROOT/'private_data.json')))
LOCK=threading.RLock();SESSIONS={};FAILURES={}
def read():
    if not PATH.exists():return {'matches':[],'individuals':[]}
    return json.loads(PATH.read_text(encoding='utf-8'))
def session(h):
    try:
        c=SimpleCookie(h.headers.get('Cookie',''));token=c['coach_session'].value
    except (KeyError,ValueError):return None
    with LOCK:
        s=SESSIONS.get(token)
        if s and time.time()<s['expires']:return s
        SESSIONS.pop(token,None)
    return None
def respond(h,status,obj,cookie=None):
    b=json.dumps(obj,ensure_ascii=False).encode();h.send_response(status);h.send_header('Content-Type','application/json; charset=utf-8');h.send_header('Cache-Control','no-store');h.send_header('Content-Length',str(len(b)))
    if cookie:h.send_header('Set-Cookie',cookie)
    h.end_headers();h.wfile.write(b)
def valid_text(v):return isinstance(v,str) and 0<len(v.strip())<=200
def validate(d):
    if not isinstance(d,dict) or set(d)!={'matches','individuals'}:raise ValueError('頂層須為 matches 與 individuals 陣列')
    if not all(isinstance(d[k],list) and len(d[k])<=10000 for k in d):raise ValueError('資料量或格式不符')
    ids=set();people={}
    def player(p):
        if not isinstance(p,dict) or not all(valid_text(p.get(k)) for k in ['id','name','school']):raise ValueError('選手須有 id、name、school')
        ident=(p['name'],p['school'])
        if p['id'] in people and people[p['id']]!=ident:raise ValueError('同一選手 ID 的姓名／學校不一致')
        people[p['id']]=ident
    for m in d['matches']:
        if not isinstance(m,dict) or not all(valid_text(m.get(k)) for k in ['id','category','teamA','teamB','source','playedAt']):raise ValueError('場次缺少必填欄位')
        if m['category'] not in ['高中男子團體','高中女子團體','國中男子團體','國中女子團體']:raise ValueError('組別名稱須使用四個正式組別名稱')
        if m['id'] in ids:raise ValueError('場次 ID 重複')
        ids.add(m['id'])
        import datetime
        try:datetime.datetime.strptime(m['playedAt'],'%Y-%m-%dT%H:%M')
        except ValueError:raise ValueError('playedAt 請用 YYYY-MM-DDTHH:MM（臺灣時間）')
        if m['teamA']==m['teamB'] or m.get('winner') not in ['A','B',None]:raise ValueError('隊伍／勝方錯誤')
        if not isinstance(m.get('points'),list) or len(m['points'])>20:raise ValueError('points 格式錯誤')
        orders=set()
        for p in m['points']:
            if not isinstance(p,dict) or type(p.get('order')) is not int or p['order']<1 or p['order'] in orders:raise ValueError('點次須為不重複正整數')
            orders.add(p['order']);kind=p.get('type')
            if kind not in ['singles','doubles'] or p.get('winner') not in ['A','B',None]:raise ValueError('單雙打或勝方格式錯誤')
            for side in ['A','B']:
                ps=p.get('players'+side)
                if not isinstance(ps,list) or len(ps)!=(1 if kind=='singles' else 2):raise ValueError('各點出賽人數不符')
                for v in ps:player(v)
            all_ids=[v['id'] for side in ['A','B'] for v in p['players'+side]]
            if len(set(all_ids))!=len(all_ids):raise ValueError('同一點選手不能重複')
            if not isinstance(p.get('games',[]),list):raise ValueError('games 格式錯誤')
            for g in p.get('games',[]):
                if not isinstance(g,list) or len(g)!=2 or any(type(x)is not int or x<0 for x in g):raise ValueError('比分須為兩個非負整數')
    for x in d['individuals']:
        if not isinstance(x,dict) or not all(valid_text(x.get(k)) for k in ['event','result','source','date']):raise ValueError('個人賽須有 event、result、source、date')
        import datetime
        try:datetime.datetime.strptime(x['date'],'%Y-%m-%d')
        except ValueError:raise ValueError('個人賽日期錯誤')
        if x.get('type') not in ['singles','doubles'] or not isinstance(x.get('players'),list) or len(x['players'])!=(1 if x['type']=='singles' else 2):raise ValueError('個人賽項目／人數不符')
        for v in x['players']:player(v)
        if len({p['id'] for p in x['players']})!=len(x['players']):raise ValueError('個人賽選手重複')
        rank=x.get('rank')
        if rank is not None and (type(rank)is not int or rank<1):raise ValueError('rank 須為正整數或 null')
    return d

def rating(wins,total):
    if total<2:return {'level':None,'confidence':'資料不足','reason':f'有效完賽樣本 {total}，至少需要 2 場；棄權／未出賽不計。'}
    rate=(wins+2.5)/(total+5)
    level=1+sum(rate>=x for x in [.35,.45,.55,.65])
    return {'level':level,'confidence':'中' if total>=8 else '低','reason':f'{wins}/{total} 勝；平滑勝率 {rate:.1%}。暫定級別，尚未校正對手強度。'}
def analyze(d):
    out=[]
    for category,team in sorted({(m['category'],m[s]) for m in d['matches'] for s in ['teamA','teamB']}):
        history=[];units={};tw=tn=0
        for m in sorted(d['matches'],key=lambda v:(v['playedAt'],v['id']),reverse=True):
            if m['category']!=category or team not in [m['teamA'],m['teamB']]:continue
            side='A' if m['teamA']==team else 'B';other='B' if side=='A' else 'A';pts=[]
            completed=m.get('winner') in ['A','B'] and not m.get('walkover',False)
            if completed:tn+=1;tw+=m['winner']==side
            for p in sorted(m['points'],key=lambda v:v['order']):
                players=p['players'+side];key=(p['type'],tuple(sorted(v['id'] for v in players)))
                u=units.setdefault(key,{'type':p['type'],'players':players,'wins':0,'total':0,'individuals':[]})
                if p.get('winner') in ['A','B'] and not p.get('walkover',False):u['total']+=1;u['wins']+=p['winner']==side
                evidence=[]
                for v in players:
                    evidence.append({'player':v,'records':[x for x in d['individuals'] if x['date']<=m['playedAt'][:10] and any(pp['id']==v['id'] for pp in x['players'])]})
                pts.append({'order':p['order'],'type':p['type'],'players':players,'opponents':p['players'+other],'winner':('勝' if p['winner']==side else '負') if p.get('winner') else '未有賽果','games':[g if side=='A' else list(reversed(g)) for g in p.get('games',[])],'evidence':evidence})
            history.append({'id':m['id'],'playedAt':m['playedAt'],'opponent':m['team'+other],'source':m['source'],'points':pts})
        for (kind,ids),u in units.items():
            rec=[x for x in d['individuals'] if x['type']==kind and tuple(sorted(p['id'] for p in x['players']))==ids and x['event'].startswith(('高' if category.startswith('高中') else '國')+('女' if '女' in category else '男'))]
            u['individuals']=rec;u['rating']=rating(u['wins'],u['total'])
            # Individual ranking provides one independent, explicit tier reference, not fictional match samples.
            ranks=[x['rank'] for x in rec if x.get('rank')]
            if ranks:
                rank=min(ranks);tier=5 if rank==1 else 4 if rank<=4 else 3 if rank<=16 else 2
                u['individualReference']={'level':tier,'reason':f'已匯入同學制／性別個人賽最佳名次 {rank}；單打依本人、雙打僅限同搭檔。僅供名次參考，不與團體勝率混算。'}
        singles=[u for u in units.values() if u['type']=='singles'];doubles=[u for u in units.values() if u['type']=='doubles']
        def group(us):
            valid=[u['rating']['level'] for u in us if u['rating']['level'] is not None]
            return {'level':math.floor(sum(valid)/len(valid)+.5) if valid else None,'confidence':'低','reason':'已有足夠樣本之出賽人選／固定搭檔平均；未含未知陣容。'}
        out.append({'category':category,'team':team,'history':history,'singles':singles,'doubles':doubles,'ratings':{'singles':group(singles),'doubles':group(doubles),'team':rating(tw,tn)}})
    return out

FEED_LAST=0
FEED_ERROR=''
def sync_feed():
    global FEED_LAST,FEED_ERROR
    url=os.environ.get('COACH_FEED_URL','')
    if not url:return
    with LOCK:
        if time.time()-FEED_LAST<180:return
        FEED_LAST=time.time()
        try:
            import urllib.request,urllib.parse
            if urllib.parse.urlparse(url).scheme!='https':raise ValueError('同步來源必須使用 HTTPS')
            with urllib.request.urlopen(url,timeout=15) as res:raw=res.read(4000001)
            if len(raw)>4000000:raise ValueError('來源資料過大')
            clean=validate(json.loads(raw));clean['updatedAt']=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
            PATH.parent.mkdir(parents=True,exist_ok=True);tmp=PATH.with_suffix('.tmp');tmp.write_text(json.dumps(clean,ensure_ascii=False),encoding='utf-8');tmp.replace(PATH);FEED_ERROR=''
        except Exception:FEED_ERROR='同步失敗，保留先前資料，請確認來源與格式。'

def handle(h,path,method):
    if not path.startswith('/coach/'):return False
    if method=='GET':
        s=session(h)
        if not s:respond(h,401,{'error':'請先登入'});return True
        if path=='/coach/scouting':
            from coach_scouting import scouting,trigger_sync
            from individual_backend import fetch_api
            trigger_sync(fetch_api)
            from urllib.parse import urlparse,parse_qs
            cutoff=parse_qs(urlparse(h.path).query).get('until',[None])[0]
            try:
                with LOCK:d=read()
                respond(h,200,scouting(d,cutoff))
            except ValueError:respond(h,400,{'error':'截止時間或分析資料格式錯誤，請檢查資料。'})
            except Exception:
                import logging
                logging.exception('Coach scouting failed')
                respond(h,500,{'error':'名單分析載入失敗，請確認部署包檔案完整，並查看伺服器日誌。'})
            return True
        if path=='/coach/analysis':
            sync_feed()
            with LOCK:d=read()
            respond(h,200,{'teams':analyze(d),'csrf':s['csrf'],'updatedAt':d.get('updatedAt'),'notice':(FEED_ERROR or ('已設定格式轉接後的資料來源，每 3 分鐘於查詢時同步。' if os.environ.get('COACH_FEED_URL') else '僅限已匯入公開資料；官方自動同步尚未啟用。'))});return True
        if path=='/coach/template':respond(h,200,{'matches':[],'individuals':[]});return True
        respond(h,404,{'error':'找不到頁面'});return True
    # Reject cross-origin mutations, including login, without assuming proxy scheme.
    origin=h.headers.get('Origin')
    if origin:
        from urllib.parse import urlparse
        if urlparse(origin).netloc!=h.headers.get('Host'):respond(h,403,{'error':'來源不符'});return True
    try:
        size=int(h.headers.get('Content-Length','0'))
        if not 0<size<=4000000:raise ValueError()
        d=json.loads(h.rfile.read(size))
        if not isinstance(d,dict):raise ValueError()
    except (ValueError,UnicodeError):respond(h,400,{'error':'JSON 格式或大小錯誤'});return True
    if path=='/coach/login':
        now=time.time();ip=h.client_address[0]
        with LOCK:
            for k in list(SESSIONS):
                if SESSIONS[k]['expires']<now:SESSIONS.pop(k)
            for k in list(FAILURES):
                if now-FAILURES[k][1]>600:FAILURES.pop(k)
            f=FAILURES.get(ip,[0,now])
            if f[0]>=10:respond(h,429,{'error':'嘗試次數過多，請於 10 分鐘後重試'});return True
            pwd=d.get('password','');user=d.get('username','')
            if not isinstance(pwd,str) or len(pwd)>200 or not isinstance(user,str):respond(h,400,{'error':'帳密格式錯誤'});return True
            if not (hmac.compare_digest(user.encode(),USER.encode()) and hmac.compare_digest(hashlib.pbkdf2_hmac('sha256',pwd.encode(),SALT,200000),PASSWORD_HASH)):
                FAILURES[ip]=[f[0]+1,f[1]];respond(h,401,{'error':'帳號或密碼錯誤'});return True
            FAILURES.pop(ip,None)
            if len(SESSIONS)>=1000:respond(h,503,{'error':'工作階段已滿'});return True
            token=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(24);SESSIONS[token]={'expires':now+7200,'csrf':csrf}
        secure='; Secure' if os.environ.get('PORT') else ''
        respond(h,200,{'ok':True,'csrf':csrf},f'coach_session={token}; HttpOnly; SameSite=Strict; Path=/coach/; Max-Age=7200'+secure);return True
    s=session(h)
    if not s:respond(h,401,{'error':'請先登入'});return True
    if not hmac.compare_digest(h.headers.get('X-CSRF-Token',''),s['csrf']):respond(h,403,{'error':'請重新登入'});return True
    if path=='/coach/sync-individual':
        from coach_scouting import trigger_sync
        from individual_backend import fetch_api
        result=trigger_sync(fetch_api);respond(h,202,result);return True
    if path=='/coach/logout':
        c=SimpleCookie(h.headers['Cookie']);SESSIONS.pop(c['coach_session'].value,None);respond(h,200,{'ok':True},'coach_session=; HttpOnly; SameSite=Strict; Path=/coach/; Max-Age=0');return True
    if path=='/coach/import':
        try:
            clean=validate(d)
            clean['updatedAt']=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime())
            with LOCK:
                PATH.parent.mkdir(parents=True,exist_ok=True);temp=PATH.with_suffix('.tmp');temp.write_text(json.dumps(clean,ensure_ascii=False),encoding='utf-8');temp.replace(PATH)
            respond(h,200,{'ok':True,'matches':len(clean['matches']),'individuals':len(clean['individuals'])})
        except ValueError as e:respond(h,400,{'error':str(e)})
        except OSError:respond(h,500,{'error':'寫入失敗；原資料未更新'})
        return True
    respond(h,404,{'error':'找不到頁面'});return True
