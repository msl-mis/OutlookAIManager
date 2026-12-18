"""6F. Per-store, offline technical index. No raw messages, recipients, prices or attachment content."""
import re,json,hashlib,sqlite3,unicodedata
from pathlib import Path
from datetime import datetime
from functools import lru_cache
from contextlib import closing
from phase6d.risk import canon,LABELS
from phase6a.rfq import PRODUCTS,FIELDS,SENSITIVE,hit
from phase2b.engine import Message,config
from matching_2d import settings,extend,scan,ownership

ROOT=Path(__file__).resolve().parents[1]
DB=ROOT/'phase6f'/'history.sqlite3'
TITLES=dict(LABELS,F='產品',X='顏色',Z='認證線索')
SPEC=('U','G','L','T','M','I','C','V','A','X','Z')
def digest(text):return hashlib.sha256(text.encode('utf8')).hexdigest()
def norm(v):return unicodedata.normalize('NFKC',str(v)).strip().upper()
@lru_cache(maxsize=1)
def rules():
    r=settings()
    return r,extend(config(),r)
def identity(address):
    address=address.strip().lower()
    if not re.fullmatch(r'[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+',address):return None
    domain=address.split('@')[1]
    r,cfg=rules()
    public=domain in set(r['public_domains'])|{'gmail.com','yahoo.com','hotmail.com','outlook.com','qq.com','163.com','icloud.com','live.com','yahoo.com.tw'}
    verified=[k for k,c in cfg['customers'].items() if address in [s.lower() for s in c['verified_addresses']] or
        (not public and domain in [s.lower() for s in c['verified_domains']])]
    if len(verified)>1:return None
    return {'sender':digest('from|'+address),'org':digest('org|'+verified[0]) if verified else '',
            'domain':digest('domain|'+domain) if not public else ''}
def add(info,k,v,loc):
    if k not in TITLES or not v or len(v)>55:return
    if k in ('P','D') and (not re.fullmatch(r'[A-Z0-9][A-Z0-9./_-]{2,50}',v) or not re.search('[0-9]',v) or 'XXXX' in v):return
    if not re.fullmatch(r'[A-Za-z0-9一-鿿./_#+% -]+',v):return
    dest=info['values'].setdefault(k,{})
    if len(dest)<10:dest.setdefault(v,loc)
def field(info,k,v,loc):
    if k=='產品線索' and v in PRODUCTS:add(info,'F',v,loc)
    if k=='顏色線索':
        color=norm(v)
        add(info,'X',dict(黑色='BLACK',白色='WHITE',紅色='RED',灰色='GRAY',黃色='YELLOW',藍色='BLUE',綠色='GREEN',GREY='GRAY').get(color,color),loc)
    if k=='認證或環境規格' and not norm(v).startswith('IP'):add(info,'Z',norm(v).replace(' ',''),loc)
    for code,value in canon(k,v):add(info,code,value,loc)
def context(address,subject,thread,when,files=(),source='新信',thread_hashed=False):
    ident=identity(address)
    if not ident or not when or hit(SENSITIVE,subject):return
    when=datetime.fromisoformat(str(when)).replace(tzinfo=None).isoformat(timespec='seconds')
    cid=norm(thread or '')
    cid=(cid.lower() if thread_hashed else digest(cid)) if re.fullmatch('[A-F0-9]{32,64}',cid) and cid.strip('0') else ''
    info=dict(ident,stamp=when,thread=cid,source=source,values={},partial=False)
    info['key']=digest('|'.join([ident['sender'],when,norm(subject),cid]))
    for i,s in enumerate([subject,*list(files)[:30]]):
        if not s or (i and hit(r'^(?:IMAGE|LOGO|OUTLOOK|SIGNATURE|IMG)[\d_-]*\.',s)):continue
        loc='主旨' if not i else '附件名'+str(i)
        text=norm(s[:500])
        if i:text=Path(text).stem.replace('_',' ')
        hits,_=scan(Message(0,'','',s if not i else '','','',(s,) if i else ()),rules()[0])
        for code,roles in hits.items():
            if ownership(roles)!='標籤衝突':add(info,'P',code,loc)
        for match in re.finditer(r'(?<![A-Z0-9-])CAS-[A-Z0-9]{2,16}-[A-Z0-9][A-Z0-9.-]{1,30}(?![A-Z0-9.-])',text):
            add(info,'P',match[0].rstrip('.'),loc)
        if hit(r'取消|暫緩|obsolete|取消報價|cancelled',text):continue
        for prod,p in PRODUCTS.items():
            if hit(p,text):add(info,'F',prod,loc)
        for k,p in FIELDS.items():
            if k in ('品號','目標價格','樣品需求','包裝線索'):continue
            for m in re.finditer(p,text,re.I):
                if k=='線長候選' and hit(r'(?:外徑|厚度|OD|PITCH|Ø)\s*[:=]?\s*$',text[:m.start()]):continue
                field(info,k,m[0].rstrip('.'),loc)
    return info

def build(job):
    info=job['history']
    for k,vs in (job.get('fields') or {}).items():
        for v,loc in vs.items():field(info,k,v,loc)
    for e in job.get('evidence') or []:
        if e['loc'].startswith('6C OCR') or e['key']=='尺寸候選':continue
        loc=re.sub(r'Excel「.*?」','Excel',e['loc'])
        field(info,e['key'],e['value'],f"附件{int(e['index'])} {loc[:42]}")
    info['partial']=bool(job.get('partial'))
    return info

def connect(path):
    db=sqlite3.connect(path,timeout=.3)
    db.execute('PRAGMA temp_store=MEMORY')
    db.executescript('''
        CREATE TABLE IF NOT EXISTS cases(
        store TEXT, id TEXT, stamp TEXT, sender TEXT, domain TEXT, org TEXT, thread TEXT, payload TEXT,
        PRIMARY KEY(store,id));
        CREATE INDEX IF NOT EXISTS by_sender ON cases(store,sender,stamp);
        CREATE INDEX IF NOT EXISTS by_org ON cases(store,org,stamp);
        CREATE INDEX IF NOT EXISTS by_domain ON cases(store,domain,stamp);
        CREATE TABLE IF NOT EXISTS anchors(store TEXT, id TEXT, tag TEXT, PRIMARY KEY(store,id,tag));
        CREATE INDEX IF NOT EXISTS by_tag ON anchors(store,tag);
    ''')
    return db
def anchors(x):
    for k in ('P','D'):
        for v in x['values'].get(k,{}):yield k+'|'+v
    if x['thread']:yield 'thread|'+x['thread']
def save(db,store,x):
    if not x['values'] and not x['thread']:return
    old=db.execute('SELECT payload FROM cases WHERE store=? AND id=?',(store,x['key'])).fetchone()
    if old and x['source'].startswith('盤點') and not json.loads(old[0])['source'].startswith('盤點'):return
    db.execute('INSERT OR REPLACE INTO cases VALUES(?,?,?,?,?,?,?,?)',(store,x['key'],x['stamp'],x['sender'],x['domain'],x['org'],x['thread'],json.dumps(x,ensure_ascii=False)))
    db.execute('DELETE FROM anchors WHERE store=? AND id=?',(store,x['key']))
    db.executemany('INSERT OR IGNORE INTO anchors VALUES(?,?,?)',[(store,x['key'],a) for a in anchors(x)])
def previous(db,store,x):
    seen=set()
    for attr in ('org','sender','domain'):
        if not x[attr]:continue
        where=f'c.store=? AND c.{attr}=? AND c.stamp<? AND c.id<>?'
        args=(store,x[attr],x['stamp'],x['key'])
        tags=list(anchors(x))
        selects=[]
        if tags:
            slots=','.join('?' for _ in tags)
            selects.append((f'SELECT c.id,c.payload FROM anchors a JOIN cases c ON c.store=a.store AND c.id=a.id WHERE {where} AND a.tag in ({slots}) ORDER BY c.stamp DESC LIMIT 150',args+tuple(tags)))
        if attr!='domain':selects.append((f'SELECT c.id,c.payload FROM cases c WHERE {where} ORDER BY c.stamp DESC LIMIT 200',args))
        for sql,params in selects:
            for key,raw in db.execute(sql,params):
                if key not in seen:
                    seen.add(key)
                    yield json.loads(raw)

def compare(x,y):
    same=x['sender']==y['sender']
    org=x['org'] and x['org']==y['org']
    domain=x['domain'] and x['domain']==y['domain']
    thread=x['thread'] and x['thread']==y['thread']
    if not(same or org or domain) or x['key']==y['key'] or y['stamp']>=x['stamp']:return
    if x['org'] and y['org'] and not org:return
    a,b=x['values'],y['values']
    def vals(z,k):return set(z.get(k,{}))
    def shared(k):return vals(a,k)&vals(b,k)
    def differs(k):return bool(a.get(k) and b.get(k) and not shared(k))
    part=shared('P')
    drawing=shared('D')
    family=shared('F')
    matches=[k for k in SPEC if shared(k) and vals(a,k)==vals(b,k)]
    strong=set(matches)&set('LGUC')
    multiple=any(len(vals(z,k))>1 for z in (a,b) for k in ('P','D','F'))
    if not (same or org) and not ((part or drawing) and (thread or len(matches)>=2)):return
    if not (part or drawing):
        if differs('F') or multiple:return
        if not((thread and not differs('P') and not differs('D') and (family or strong))
               or (family and len(matches)>=3 and len(strong)>=2)):return
    if not (same or org):identity='同網域，客戶待確認'
    else:identity='同寄件人' if same else '已核對客戶'
    why=[identity]
    if part:why.append('同品號 '+sorted(part)[0])
    if drawing:why.append('同圖號 '+sorted(drawing)[0])
    if thread:why.append('同一往返串')
    if family:why.append('相同產品類別 '+sorted(family)[0])
    cautions=[]
    if multiple:cautions.append('含多品項，規格未逐項配對')
    if differs('P'):cautions.append('品號不同，分案處理')
    if differs('D'):cautions.append('圖號不同')
    if differs('F'):cautions.append('產品類別不同')
    if y['source'].startswith('盤點'):cautions.append('舊案僅有主旨與附件名稱')
    if y['partial'] or x['partial']:cautions.append('部分資料未核對')
    if not part and not drawing:cautions.append('缺少共同品號或圖號，不認定為同一案件')
    changes=[];details=[]
    for k in ('P','D','R',*SPEC):
        left,right=vals(b,k),vals(a,k)
        if not left or not right:continue
        def show(v):return '、'.join(sorted(v)[:3])+(' 等' if len(v)>3 else '')
        desc=TITLES[k]+' '+show(left)
        if left!=right:
            desc+=' → '+show(right)
            changes.append(desc)
        def loc(z):return '、'.join(dict.fromkeys(list(z[k].values())[:3])).replace('本次內文','內文')
        details.append(desc+'〔歷史 '+loc(b)+'／本次 '+loc(a)+'〕')
    score=50*bool(part)+40*bool(drawing)+18*bool(thread)+6*bool(family)+3*len(matches)+10*bool(same or org)-6*multiple
    return dict(score=score,source=y['source'],key=y['key'],date=y['stamp'],thread=y['thread'],why=why,
                internal=bool(same or org),changes=changes,details=details,cautions=cautions,
                common=[TITLES[k] for k in matches])
def lookup(db,store,x):
    results=[m for y in previous(db,store,x) if (m:=compare(x,y))]
    results.sort(key=lambda r:(r['score'],r['date']),reverse=True)
    chosen=[];used=set()
    for r in results:
        group=(r['thread'] or r['key'],tuple(w for w in r['why'] if w.startswith(('同品號','同圖號'))))
        if group in used:continue
        used.add(group);chosen.append(r)
        if len(chosen)==3:break
    return chosen
def present(found):
    txt=['6F 歷史相似案件 ｜ 待確認','只比對本機已索引、早於本次的資料。箭頭表示歷史值到本次值。未核實的舊條件不可沿用。']
    if not found:txt.append('目前沒有足夠證據可列出相似案件。這不代表沒有舊案。')
    eng=[]
    for i,r in enumerate(found,1):
        ref=r['date'].replace('T',' ')+' '+r['source']
        txt+=['',f'{i}. {ref}','依據　'+'、'.join(r['why'])]
        if r['common']:txt.append('相同欄位　'+'、'.join(r['common']))
        if r['changes']:txt.append('不同欄位　'+'；'.join(r['changes']))
        if r['cautions']:txt.append('待確認　'+'；'.join(r['cautions']))
        txt+=['・'+v for v in r['details']]
        if r['internal'] and len(eng)<2:
            line='・'+ref+'，'+'、'.join(r['why'][1:])
            if r['changes']:line+='。差異（舊 → 新）　'+'；'.join(r['changes'][:4])
            elif r['common']:line+='。相同欄位　'+'、'.join(r['common'])
            if r['cautions']:line+='。'+'；'.join(r['cautions'])
            eng.append(line[:460])
    if eng:eng.append('請核對原圖、版本、材料及模具能否共用，勿直接沿用舊案條件。')
    return '\n'.join(txt),eng
def handle(job,path=DB):
    x=build(job)
    store=job['historyStore']
    if not re.fullmatch('[a-fA-F0-9]{64}',store):raise ValueError()
    with closing(connect(path)) as db,db:
        result=lookup(db,store,x)
        save(db,store,x)
    return present(result)

