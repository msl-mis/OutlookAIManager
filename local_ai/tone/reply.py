"""Local tone-matched reply text. Talks only to a llama-server it starts on 127.0.0.1 and stops again.
Modes (JSON on stdin, JSON on stdout):
  pool       {rows, keep, cap, cutoff} -> merged tone examples, newest first
  signature  [sent bodies] -> {"markers": [...]} guessed signature start lines
  reply      incoming mail + examples -> {"text": ...} or {"skip": reason}
Shared defaults come from config.json; the owner's name, signature markers and opt-in from user.json (never in git)."""
import json,re,sys,time,socket,subprocess as sp,urllib.request,os
from collections import Counter
from pathlib import Path
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path[:0]=[str(ROOT/'app'/'core'),str(ROOT/'app')]
from daily import strip_history,BOUNDARY
def load_config():
    cfg=json.loads((HERE/'config.json').read_text('utf-8-sig'))
    user=HERE/'user.json'
    if user.is_file():cfg.update(json.loads(user.read_text('utf-8-sig')))
    for k in ('server','model'):
        p=Path(cfg.get(k,''))
        cfg[k]=str(p if p.is_absolute() else ROOT/p)
    cfg.setdefault('signatureMarkers',[])
    cfg.setdefault('ownerName','本人')
    return cfg
CFG=load_config()
zh=lambda t:len(re.findall(r'[㐀-鿿]',t))
en=lambda t:len(re.findall(r'[A-Za-z]{2,}',t))
def readable(t,z=5,e=5):
    return zh(t)>z or en(t)>=e
def tidy(t):
    return '\n'.join(l.strip() for l in t.replace('\r','').splitlines() if l.strip())
_markers=[m for m in CFG['signatureMarkers'] if m and m.strip()]
SIG=re.compile(r'(?m)^\s*(?:'+'|'.join(re.escape(m.strip())+(r'\s*$' if m.isascii() else '') for m in _markers)+')') if _markers else None
def own(text):
    t=strip_history(text or '')
    m=SIG.search(t) if SIG else None
    if m:t=t[:m.start()]
    return tidy(t)
def kind(t):
    if re.search('品質|客訴|不良|異常|defect|complaint',t,re.I):return '品質'
    if re.search('詢價|報價|RFQ|quot|價格|price',t,re.I):return '詢價'
    if re.search('交期|出貨|delivery|lead time|ETD|ETA|進度',t,re.I):return '交期'
    if re.search('樣品|sample|圖面|圖檔|drawing|規格',t,re.I):return '技術'
    return '一般'

def build_pool(job):
    """New rows become examples, merged with the kept ones: no duplicates, nothing older than cutoff, newest first, at most cap."""
    out,seen=[],set()
    for e in job.get('keep',[]):
        if e.get('text') and e['text'] not in seen:seen.add(e['text']);out.append(e)
    for r in job.get('rows',[]):
        a=own(r.get('body',''))
        if not 10<=len(a)<=900 or not readable(a,5,4) or a in seen:continue
        seen.add(a)
        out.append(dict(to=[x.lower() for x in r.get('to',[])],time=r['time'],conv=r.get('conv',''),subject=r.get('subject',''),text=a,kind=kind(r.get('subject','')+a)))
    cutoff=job.get('cutoff','')
    out=[e for e in out if e['time']>=cutoff]
    out.sort(key=lambda e:e['time'],reverse=True)
    return out[:int(job.get('cap',400))]

CLOSING=re.compile(r'(?i)^(?:~*\s*)?(?:best regards|kind regards|regards|thanks|thank you|br|謝謝|感謝|敬祝|順頌|商祺|平安)[~!！,.，。 ]*$')
def signature(bodies):
    """Lines that end most of the owner's own mails; the earliest of them is where the signature starts."""
    tails=[]
    for b in bodies:
        lines=[l.strip() for l in BOUNDARY.split((b or '').replace('\r',''))[0].splitlines() if l.strip()]
        if len(lines)>=2:tails.append(lines[max(1,len(lines)-12):])   # never the greeting line
    if len(tails)<3:return {'markers':[]}
    count=Counter(l for t in tails for l in set(t))
    common={l for l,c in count.items() if c>=max(3,.4*len(tails)) and 2<=len(l)<=60 and not CLOSING.match(l)}
    first=Counter(next((l for l in t if l in common),None) for t in tails)
    first.pop(None,None)
    if not first:return {'markers':[],'name':''}
    top=first.most_common(1)[0][0]
    name=top if len(top)<=20 and not re.search(r'[\d@:：/]',top) else ''
    return {'markers':[top],'name':name}

def examples(pool,frm,conv,when,k,k_=3):
    dom=frm.split('@')[-1]
    usable=[e for e in pool if e.get('conv')!=conv and e['time']<when]
    def score(e):
        return (frm in e['to'],any(x.endswith('@'+dom) for x in e['to']),e['kind']==k,e['time'])
    return sorted(usable,key=score,reverse=True)[:k_]

SYSTEM=(f'你是{CFG["ownerName"]}的郵件助理，替本人用本人的語氣寫回信草稿。\n'
 '規則：\n1. 仔細模仿範例的長度、開頭稱呼、用語、標點與結尾習慣。篇幅跟範例差不多，不要寫得比範例長很多。\n'
 '2. 只輸出回信正文，不要主旨、不要簽名檔、不要任何說明。\n'
 '3. 不可自行編造原信沒有的價格、交期、數量、日期或承諾；需要這類資訊時寫【待確認】。\n'
 '4. 你是收信的本人，不是寄件人：不要複述或改寫來信內容，要寫本人對這封信的回應（確認、提問、安排或請對方提供資料）。\n'
 '5. 回信語言跟來信相同：中文來信用繁體中文，英文來信用英文。')

def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]
def available_gb():
    try:
        from local_ai import bench
        return bench.mem()
    except Exception:return 99

def generate(prompt):
    exe,model=Path(CFG['server']),Path(CFG['model'])
    if not exe.is_file() or not model.is_file():raise FileNotFoundError('model')
    if available_gb()<CFG.get('minFreeGB',6):raise MemoryError('memory')
    deadline=time.monotonic()+CFG.get('timeoutSec',150)
    port=free_port()
    p=sp.Popen([str(exe),'-m',str(model),'--host','127.0.0.1','--port',str(port),'-t',str(CFG.get('threads',4)),
                '-c','4096','--no-webui','--log-disable'],stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.DEVNULL,cwd=str(exe.parent),
               creationflags=sp.CREATE_NO_WINDOW|sp.BELOW_NORMAL_PRIORITY_CLASS)
    try:
        base=f'http://127.0.0.1:{port}'
        while True:
            if p.poll() is not None:raise RuntimeError('server exited')
            if time.monotonic()>deadline:raise TimeoutError()
            try:
                with urllib.request.urlopen(base+'/health',timeout=2) as r:
                    if r.status==200:break
            except Exception:time.sleep(.5)
        body=json.dumps({'messages':[{'role':'system','content':SYSTEM},{'role':'user','content':prompt}],
            'temperature':0.4,'top_p':0.9,'max_tokens':400,'chat_template_kwargs':{'enable_thinking':False}}).encode()
        req=urllib.request.Request(base+'/v1/chat/completions',body,{'Content-Type':'application/json'})
        left=max(5,deadline-time.monotonic())
        with urllib.request.urlopen(req,timeout=left) as r:res=json.load(r)
        return res['choices'][0]['message']['content']
    finally:
        if p.poll() is None:p.kill();p.wait()

NUM=re.compile(r'\d+(?:[./:-]\d+)*')
def check(text,source):
    t=re.sub(r'```.*?```','',text,flags=re.S).strip()
    lines=[l.rstrip() for l in t.replace('\r','').splitlines()]
    while lines and (not lines[-1].strip() or (SIG and SIG.match(lines[-1]))):lines.pop()
    t='\n'.join(lines).strip()
    if not t or len(t)>1200 or not readable(t,1,3):raise ValueError('bad output')
    invented=[n for n in dict.fromkeys(NUM.findall(t)) if n not in source]
    if invented:t='【請核對 AI 寫的數字：'+'、'.join(invented)+'】\n'+t
    return t

def reply(job):
    incoming=tidy(strip_history(job.get('body','')))
    if not readable(incoming):return {'skip':'來信內容太少'}
    if len(incoming)>6000:return {'skip':'來信過長'}
    frm=job['address'].lower()
    ex=examples(job.get('pool',[]),frm,job.get('conv',''),job['time'],kind(job['subject']+incoming))
    if not ex:return {'skip':'沒有語氣範例'}
    parts=['以下是本人過去親自寫的回信範例：']
    for i,e in enumerate(ex,1):parts.append(f'【範例{i}】主旨：{e["subject"]}\n{e["text"]}')
    parts.append(f'現在請替本人回覆這封來信。\n寄件人：{job.get("name","")}\n主旨：{job["subject"]}\n附件數：{job.get("attachments",0)}\n內文：\n{incoming[:1500]}')
    t=time.perf_counter()
    text=check(generate('\n\n'.join(parts)),job['subject']+'\n'+incoming)
    return {'text':text,'seconds':round(time.perf_counter()-t,1)}

if __name__=='__main__':
    data=json.load(sys.stdin)
    mode=sys.argv[1]
    if mode=='pool':out=build_pool(data)
    elif mode=='signature':out=signature(data)
    else:
        try:out=reply(data)
        except Exception as e:out={'error':type(e).__name__}
    sys.stdout.write(json.dumps(out,ensure_ascii=True))
