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
 '4. 你是收信的本人，不是寄件人。動筆前先分清楚「誰要給誰」：\n'
 '   - 對方請我們提供東西（例如 please send me、請提供、麻煩寄給我）：回覆會準備並提供，不可反過來請對方提供同一樣東西。不確定能不能提供時寫【待確認】，不要說已經附上或已經寄出。\n'
 '   - 對方請我們確認（例如 圖面如附請確認、please confirm）：回覆收到，本人確認後再回覆，不可反過來請對方確認，也不要說已經確認好了。\n'
 '   - 對方只是給我們東西或通知，沒有要求：回覆收到或道謝。\n'
 '   - 真的缺資料才能處理時，才請對方補充，而且不能是對方正在跟我們要的那一樣。\n'
 '   不要複述或改寫來信內容，也不要把主旨裡的字當成對方的要求。\n'
 '5. 回信語言跟來信相同：中文來信用繁體中文，英文來信用英文。')

def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));return s.getsockname()[1]
def available_gb():
    try:
        from local_ai import bench
        return bench.mem()
    except Exception:return 99

def generate(prompt,deadline=None):
    exe,model=Path(CFG['server']),Path(CFG['model'])
    if not exe.is_file() or not model.is_file():raise FileNotFoundError('model')
    if available_gb()<CFG.get('minFreeGB',6):raise MemoryError('memory')
    deadline=deadline or time.monotonic()+CFG.get('timeoutSec',150)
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
# 中文數字只看後面接量詞或日期單位的（七個、十二張、三天）；單獨的「一個、一下」是慣用語，不算。
ZHNUM=re.compile(r'(?<!第)([一二兩三四五六七八九十百]+)(?=\s*(?:個|封|份|張|件|條|項|款|套|組|支|箱|批|種|天|日|週|周|月|年|小時|分鐘|元))')
_DIGIT={c:i for i,c in enumerate('零一二三四五六七八九')}|{'兩':2}
def zhvalue(s):
    total=cur=0
    for c in s:
        if c in '十百':total+=(cur or 1)*(10 if c=='十' else 100);cur=0
        else:cur=_DIGIT[c]
    return total+cur
def invented(text,source):
    values={zhvalue(m[1]) for m in ZHNUM.finditer(source)}
    has=lambda n:re.search(r'(?<!\d)'+re.escape(n)+r'(?!\d)',source)
    bad=[n for n in NUM.findall(text) if not has(n) and not (n.isdigit() and int(n) in values)]
    bad+=[m[1] for m in ZHNUM.finditer(text) if m[1]!='一' and m[1] not in source and zhvalue(m[1]) not in values and not has(str(zhvalue(m[1])))]
    return list(dict.fromkeys(bad))

# 檢查草稿是不是把對方的要求反過來丟回給對方。只比同一類動作（提供／確認）和同一樣東西，正常的補問不擋。
_GIVE='提供|寄|傳|發給|給'
_SURE='確認|核對|檢查'
_EGIVE='send|provide|share|forward|give'
_ESURE='confirm|check|verify|review'
_POLITE=r'(?:您|你|貴司|幫忙|協助|幫|盡快|儘快|先|再|也|一併|直接|麻煩|\s)*'
_EPOLITE=r'(?:\s+(?:also|kindly|please|help|to|you|us|me))*\s+'
_END=r'[^，,。!！?？;；\n]*'
_EEND=r'[^.!?;\n]*'
def _asks(text,incoming):
    """(動作類別, 要求的內容)。來信的稱呼可能夾在中間（請嘉芬提供），草稿則只認直接對收信人說的。"""
    gap=r'[^，,。!！?？\n]{0,8}?' if incoming else _POLITE
    out=[]
    for cls,z,e in (('give',_GIVE,_EGIVE),('sure',_SURE,_ESURE)):
        for m in re.finditer(r'(?<![會已邀申])(?:請|麻煩|煩請|可否|能否|是否可以|幫忙)'+gap+'(?:'+z+')('+_END+')',text):out.append((cls,m[1]))
        for m in re.finditer(r'(?i)\b(?:please|pls|kindly|(?:could|can|would|will) you)'+_EPOLITE+'(?:'+e+r')\b('+_EEND+')',text):out.append((cls,m[1]))
    return out
_ESTOP=set('the a an us me to your our this that these those it them him her any some all by asap soon again as well new'.split())
def _head(obj):
    """要求的東西的主詞：中文取最後兩個字，英文取 for/of/with 之前最後一個字。"""
    z=re.split('以便|以利|方便|讓我|供我|給我|過來|一下|後|，',obj)[0]
    z=''.join(re.findall('[一-鿿]+',z))
    z=re.sub('^(?:我們|我)|(?:嗎|呢|喔|哦|謝謝|感謝)$','',z)
    if len(z)>=2:return z[-2:]
    e=re.split(r'(?i)\b(?:for|of|with|about|from|so|if|when|before|and|which|at|on|in)\b',obj)[0]
    w=[x for x in re.findall('[a-z]{2,}',e.lower()) if x not in _ESTOP]
    return re.sub('s$','',w[-1]) if w else ''
def mirrored(incoming,subject,text):
    asked=_asks(incoming,True)
    for cls,obj in _asks(text,False):
        same=[o for c,o in asked if c==cls]
        if not same:continue
        head=_head(obj)
        if not head:return True
        # 來信沒寫明是哪一樣（Please send it to me、請確認）時，看整封信和主旨
        for o in same:
            if head in ((o if _head(o) else incoming+'\n'+subject).lower()):return True
    return False

HEADER=re.compile(r'(?im)^[ \t]*(?:from|寄件者|寄件人|发件人)[ \t]*[:：][ \t]*(.+)$')
HEADLINE=re.compile(r'(?i)^\s*(?:from|sent|date|to|cc|bcc|subject|importance|attachments|寄件者|寄件人|寄件日期|日期|傳送時間|收件者|收件人|副本|密件副本|主旨|附件|重要性|发件人|发送时间|收件人|抄送|主题)\s*[:：]')
def previous(body,own_addresses):
    """來信正下方引用的那一封如果是本人寫的，回傳它的內文，讓 AI 知道前因；否則回傳空字串。"""
    b=(body or '').replace('\r','')
    m=HEADER.search(b)
    if not m:return ''
    who=m[1].lower()
    name=CFG['ownerName']
    if '@' in who:mine=any(re.search(r'(?<![\w.+-])'+re.escape(a.lower())+r'(?![\w.-])',who) for a in own_addresses if a)
    else:mine=name!='本人' and len(name)>=2 and name.lower() in who
    if not mine:return ''
    lines=b[m.end():].split('\n')
    while lines and (not lines[0].strip() or HEADLINE.match(lines[0])):lines.pop(0)
    return own('\n'.join(lines))[:400]

def check(text,source):
    t=re.sub(r'```.*?```','',text,flags=re.S).strip()
    lines=[l.rstrip() for l in t.replace('\r','').splitlines()]
    while lines and (not lines[-1].strip() or (SIG and SIG.match(lines[-1]))):lines.pop()
    t='\n'.join(lines).strip()
    if not t or len(t)>1200 or not readable(t,1,3):raise ValueError('bad output')
    bad=invented(t,source)
    if bad:t='【請核對 AI 寫的數字：'+'、'.join(bad)+'】\n'+t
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
    before=previous(job.get('body',''),job.get('own',[]))
    if before:parts.append('【這封來信是在回覆本人先前寫的信，僅供了解前因，不要重複再要求一次】\n'+before)
    if _asks(incoming,True):parts.append('提醒：這封信裡有對方請我們提供或確認東西。回覆要寫的是「我們會去準備」或「我們確認後回覆」，不是請對方做同一件事。')
    t=time.perf_counter()
    deadline=time.monotonic()+CFG.get('timeoutSec',150)
    source=job['subject']+'\n'+incoming+'\n'+before
    text=check(generate('\n\n'.join(parts),deadline),source)
    if mirrored(incoming,job['subject'],text):
        parts.append('注意：上一次的草稿把對方的要求反過來丟回給對方，是錯的。這次要寫的是「我們會去做」，不可以請對方提供或確認同一樣東西。')
        text=check(generate('\n\n'.join(parts),deadline),source)
        if mirrored(incoming,job['subject'],text):return {'skip':'AI 把要求寫反'}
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
