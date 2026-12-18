"""Offline comparison, aggregate daily reports. No Outlook or network access."""
import re,sys,json,unicodedata,hashlib,statistics
from difflib import SequenceMatcher
from collections import Counter,defaultdict
from pathlib import Path
from datetime import datetime,date,timedelta,timezone
ROOT=Path(__file__).resolve().parent
TAIPEI=timezone(timedelta(hours=8))
ENDINGS={'謝謝':'謝謝。','感謝':'感謝。','thanks':'Thanks.','thank you':'Thank you.'}
BOUNDARY=re.compile(r'(?im)^\s*(?:>|_{5,}|-{2,}\s*(?:original message|forwarded message|原始郵件|轉寄)|(?:from|sent|to|subject|寄件者|寄件人|发件人|收件者|寄件日期|主旨|原始郵件|轉寄郵件)\s*[:：]|on .{1,350} wrote:|.{0,200}(?:寫道|写道)[:：]|begin forwarded message|--\s*$|sent from my|從我的.+傳送|此郵件及|disclaimer|confidentiality notice)')
SIGNATURE=re.compile(r'(?im)^(?:~*\s*)?(?:best regards|kind regards|regards|thanks|thank you|謝謝|感謝)[~!！,.，。 \t]*$')
RULES={
 '價格或幣別':r'(?:NT\$|USD|EUR|RMB|TWD|\$)\s*\d+(?:[.,]\d+)*|(?:價格|報價|單價|price|cost)\s*[:：]?\s*\d+(?:\.\d+)?|\d+(?:\.\d+)?\s*(?:元|美元)',
 '交期或日期':r'\d{1,4}[-/月]\d{1,2}(?:[/日-]\d{1,2})?|今天|明天|下週|本週|月底|tomorrow|next week|by (?:Mon|Tue|Wed|Thu|Fri)\w*',
 '數量或起訂量':r'(?:MOQ|數量|QTY)\s*[:：]?\s*[\d,]+|[\d,]+\s*(?:pcs|pieces|件|條|個|套)',
 '確定性承諾':r'保證|承諾|確定出貨|一定會|已確認|可以交貨|guarantee\w*|we confirm|will ship|confirmed delivery',
 '條件或保留語':r'待確認|確認後|以.{1,15}為準|暫估|預計|尚未確認|subject to|pending|tentative|estimated|once .{1,20}confirm',
 '催辦或時限':r'盡快|最晚|務必|請於|急件|asap|urgent|by end of day',
 '要求補充資訊':r'請提供|再請|請協助|是否方便|請問|could you|please provide|please confirm',
 '品號或工單':r'CAS-[A-Z0-9-]+|工單\s*[:：]?\s*[A-Z0-9./-]+'}
def clean(text):
    return re.sub(r'\s+','',unicodedata.normalize('NFKC',text)).casefold()
def strip_history(text):
    text=BOUNDARY.split(text.replace('\r',''))[0].strip()
    sig=SIGNATURE.search(text)
    if sig and text[sig.end():].strip():
        tail=text[sig.end():].strip()
        if re.search(r'(?i)@|電話|公司|電話|地址|\b(?:tel|fax|corp|ltd)\b',tail) and not re.search(r'(?im)^(?:另請|提醒|備註|P\.?S\.?|請|補充)',tail):
            text=text[:sig.end()].strip()
    return text
def ending(t):
    if not t:return ''
    x=t.splitlines()[-1].lower().strip(' ~.,。!！,，')
    return ENDINGS.get(x,'')
def compare(packet):
    a=packet['initial'].strip()
    b=strip_history(packet['final'])
    x,y=clean(a),clean(b)
    if not x or not y or max(len(x),len(y))>4500:
        return {'status':'無法可靠分段或篇幅過長'}
    if packet.get('subjectChanged') or packet.get('addressChanged'):
        return {'status':'主旨或回覆對象變更，待確認'}
    shared=sum(t.size for t in SequenceMatcher(None,x,y,autojunk=False).get_matching_blocks())
    tags=[]
    def collect(p,t):
        return Counter(clean(m[0]) for m in re.finditer(p,unicodedata.normalize('NFKC',t),re.I))
    for label,pattern in RULES.items():
        old,new=collect(pattern,a),collect(pattern,b)
        if old!=new:tags.append(('新增' if not old else '移除' if not new else '調整')+label)
    if ending(a)!=ending(b):tags.append('結尾變更')
    if clean(a.splitlines()[0])!=clean(b.splitlines()[0]):tags.append('首行變更')
    if x==y:tags=[]
    return dict(status='已比對',rate=round(100*(1-2*shared/(len(x)+len(y))),1),
                added=len(y)-shared,removed=len(x)-shared,tags=tags,
                ending=ending(b),lang='zh' if re.search('[一-鿿]',a) else 'en')
def save(path,text):
    if path.exists() and path.read_text('utf8')==text:return
    tmp=path.with_suffix('.partial')
    tmp.write_text(text,encoding='utf8')
    tmp.replace(path)
def key(contact,kind,team,lang):
    return '|'.join([contact,kind,team,lang])
def adjust(body,addr,kind,team,root=ROOT):
    if not addr or '@' not in addr:return body
    try:
        prefs=json.loads((root/'preferences.json').read_text('utf8'))
        contact=hashlib.sha256(addr.lower().encode()).hexdigest().upper()
        old=ending(body)
        if not old:return body
        lang='zh' if re.search('[一-鿿]',body) else 'en'
        chosen=prefs.get(key(contact,kind,team,lang))
        if chosen not in (['謝謝。','感謝。'] if lang=='zh' else ['Thanks.','Thank you.']):return body
        return body.rsplit('\n',1)[0]+'\n'+chosen if '\n' in body else body
    except (OSError,ValueError,AttributeError):return body
def summarize(root=ROOT,today=None):
    today=today or datetime.now(TAIPEI).date()
    data=json.loads((root/'progress.json').read_text('utf-8-sig'))
    folder=root/'daily'
    folder.mkdir(exist_ok=True)
    start=date.fromisoformat(data['start'][:10])
    days=defaultdict(list)
    patterns=defaultdict(list)
    open_count=Counter()
    for record in data['records'].values():
        for op in record.get('actions',[]):
            if not op:continue
            name={'reply':'回覆','final':'正式回覆'}.get(op['kind'],'內部追問' if op.get('trigger7d') else '轉發')
            when=op.get('sentDay')
            if not when:
                if op.get('phase')=='verified' and not op.get('obsolete7d'):open_count[op['started'][:10]]+=1
                continue
            day=date.fromisoformat(when)
            if day>=today:continue
            c=op.get('comparison') or {'status':'無初稿或無法比對'}
            days[day].append((name,op,c))
            if c['status']=='已比對' and op.get('contact') and day>=today-timedelta(days=90):
                group=key(op['contact'],'chase' if op['kind']=='forward' and op.get('trigger7d') else op['kind'],op.get('team',''),c['lang'])
                patterns[group].append((day,c))
    prefs={}
    trends=[]
    for group,observations in patterns.items():
        recent=[r for _,r in sorted(observations,key=lambda p:p[0])[-10:]]
        if len(recent)<3:continue
        phrase,n=Counter(r['ending'] for r in recent).most_common(1)[0]
        if phrase and n>=3 and n/len(recent)>=.8:prefs[group]=phrase
        for label,count in Counter(t for r in recent for t in r['tags']).most_common():
            if count>=3:trends.append(f'{group[:10]}　{group.split("|")[1]}　{label} {count}/{len(recent)}')
    save(root/'preferences.json',json.dumps(prefs,ensure_ascii=False,indent=2))
    save(folder/'累積觀察.txt','近 90 天每位來信者、動作、部門與語言各取最近 10 筆。僅列出現至少三次的變動。\n'+('\n'.join(trends) or '尚無足夠樣本。')+f'\n符合結尾偏好門檻的群組共 {len(prefs)} 組。')
    day=start
    while day<today:
        rows=days[day]
        rates=[c['rate'] for _,_,c in rows if c['status']=='已比對']
        summary=[f'{day}　草稿與實寄差異（台北時間）',f'依寄出日期統計，已配對 {len(rows)} 封，可比較 {len(rates)} 封，待確認 {len(rows)-len(rates)} 封。']
        if rates:summary.append(f'平均差異 {statistics.mean(rates):.1f}%，中位數 {statistics.median(rates):.1f}%，標準化後相同 {rates.count(0)} 封。')
        else:summary.append('沒有可比較的樣本，無法計算差異率。')
        counts=Counter(t for _,_,c in rows for t in c.get('tags',[]))
        summary+=['','需核對的變動', '、'.join(f'{k} {v} 封' for k,v in counts.most_common()) or '沒有可列出的變動。','','逐封紀錄']
        for name,op,c in rows:
            tag=f'{op.get("sentTime","")}　{name} {op.get("team","")}　來源 {(op.get("contact") or "未知")[:10]}　草稿 {op["token"][:8]}'
            if c['status']=='已比對':
                detail=f'{c["rate"]}%　增加 {c["added"]} 字、移除 {c["removed"]} 字　'+('、'.join(c['tags']) or '無特定變動標記')
            else:detail=c['status']
            summary.append(tag+'　'+detail)
        summary+=['','僅計有識別碼且核對寄件帳戶的郵件。未寄出、另寫新信或遺失識別碼不計入。','盡量排除引用與簽名，再忽略空白、全半形及英文大小寫。差異率為增加與移除字元數除以兩版總字元數。','關鍵詞只提示需核對的變更，不代表業務風險已成立。']
        save(folder/f'{day}.txt','\n'.join(summary))
        day+=timedelta(days=1)
if __name__=='__main__':
    if sys.argv[1]=='compare':print(json.dumps(compare(json.load(sys.stdin)),ensure_ascii=True))
    else:summarize()

