"""Read-only recommendations. No Outlook APIs. Never persist body text."""
import re,sys,json,os
from pathlib import Path
from datetime import datetime
from html import escape
from collections import Counter
ROOT=Path(__file__).resolve().parent
BASE=ROOT.parent
sys.path[:0]=[str(BASE/'habits'),str(BASE)]
from habits import authored,CFG,RULES
from matching_2d import classify,scan,norm
from engine.engine import Message
ACTIONS=('回覆','轉發','回覆＋轉發','建議歸檔','待確認','依規則略過')
TASKS={
 '工程':('確認圖面、規格版本、可製造性及樣品需求','請工程核對圖面與規格，列出可行性、缺件和待確認問題。'),
 '生管':('確認訂單、數量及要求交期','請生管核對庫存、排程與可出貨日期。'),
 '品保':('核對異常描述、批號、數量及照片','請品保評估異常範圍、所需證據與處理方式。')}
def match(p,t):return bool(re.search(p,t,re.I))
def style_for(style,lang,domain):
    groups=(style or {}).get('groups',{})
    for key in ('網域 '+domain,lang):
        g=groups.get(key,{})
        if g.get('n',0)<3:continue
        def pick(field):
            for phrase,n in g.get(field,{}).items():
                if phrase!='未辨識' and n>=2 and (phrase.isascii()==(lang=='英文為主')):
                    return phrase
            return '待確認'
        a,b=pick('open'),pick('close')
        if a!='待確認' or b!='待確認':return f'{lang}，開頭 {a}，結尾 {b}（參考 {g["n"]} 封）'
    return lang+'，稱呼及結尾待核對'
def responsibility(row,text):
    """Only use the newest message. Recipient names are transient, never logged."""
    import unicodedata
    def clean(x):
        return unicodedata.normalize('NFKC',x).casefold().strip()
    names=set()
    for raw in row.get('selfNames') or []:
        for part in re.findall(r'[a-z]{3,}|[一-鿿]{2,5}',clean(raw)):
            if part in ('sales','team','all','admin','manager','service','info','user'):continue
            names.add(part)
            if re.fullmatch('[一-鿿]{3}',part):names.add(part[-2:])
    multi=row.get('toCount',1)>1
    first=clean(text).lstrip('\ufeff \n\t')
    if row.get('origin')=='internal':
        # A To address and an RFQ subject alone do not establish who owns the quote.
        scope=clean(row.get('subject',''))+'\n'+first
        if match(r'詢價|報價|报价|询价|\brfq\b|\bquote\b|quotation|inquiry|介紹|引薦|轉介',scope):
            target=r'(?:請(?:由)?|麻煩|交由|改由|由|指派給|交給|轉給)\s*@?([一-鿿]{2,4}?|[a-z]{2,24})\s*(?:負責|協助|幫忙|跟進|接手|處理|報價|报价|提供報價|出價)'
            for m in re.finditer(target,first):
                if m[1] not in names and m[1] not in ('協助','幫忙','提供','直接','儘快','盡快','先行','代為','安排','評估','重新','先幫忙','再幫忙','再協助','先協助','盡速','負責','協助提供','幫忙提供'):
                    return '另有指定承辦人或分工不明，請核對報價責任'
            if match(r'僅供參考|只是知會|只需知悉|無需處理|不必處理|不用處理|已請他人|請勿轉|不要轉|勿轉|不需轉|不必轉|不用轉|禁止轉|取消報價|暫緩報價|不用報價|無需報價|不必報價|do not forward|no action required',first):
                return '有知會、暫緩或轉寄限制，請核對本次指示'
            if match(r'介紹|引薦|轉介|引介|牽線|介紹信|introduc|referral',scope) and not match(r'(?:請|麻煩|煩請)(?:你|您)?(?:協助|幫忙|提供|直接|負責|儘快|盡快|先行|代為|重新|評估|\s)*(?:報價|报价|估價|提供單價)|please (?:provide a )?quot',first):
                return '客戶引介，尚未確認由本人報價或直接聯絡對象'
    token=r'(?:[一-鿿]{2,5}?|[a-z][a-z.\'-]{1,30})'
    greeting=re.match(r'^(?:(?:dear|hi|hello)(?![a-z])[ \t:]*|@|您好[, :]+|你好[, :]+)@?('+token+r')(?=[\s,!:。、]|您好|你好|請|麻煩|$)',first)
    if not greeting:
        greeting=re.match(r'^@?('+token+r')\s*(?:您好|你好|早安|午安|晚安)',first)
    if not greeting and multi:
        greeting=re.match(r'^('+token+r')\s*[,!:、]\s*(?:請|麻煩|煩請|please)',first)
    if greeting:
        who=greeting[1].strip('.')
        if who in ('please','thanks','thank','can','could','would','we','i','請問','您好','你好'):
            return '多人收件，未確認本次要求由本人處理' if multi else ''
        if who in names:
            if re.search(r'^\s*(?:、|&|and\b|與|及)',first[greeting.end():]):
                return '同時點名多人，請核對各自分工'
            return ''
        return '開頭稱呼未能確認為本人，請核對實際承辦人'
    if multi and (row.get('origin')=='internal' or re.match(r'(?i)^\s*(?:re|回覆|回复)\s*[:：]',row.get('subject',''))):
        return '多人收件，未確認本次要求由本人處理'
    return ''

# ---------- 個人回覆規則（app\core\reply-rules.json，由右鍵信封「回覆規則」設定） ----------
RULES_FILE=BASE/'core'/'reply-rules.json'
_rules_cache=[None,None]
def personal_rules():
    """讀不到或格式壞掉時回傳 {'_broken':True}，照預設判斷（設定畫面和通知區域會提示）。"""
    try:
        stamp=RULES_FILE.stat().st_mtime
    except OSError:
        return {}
    if _rules_cache[0]!=stamp:
        try:
            data=json.loads(RULES_FILE.read_text('utf-8-sig'))
            _rules_cache[:]=[stamp,data if isinstance(data,dict) else {'_broken':True}]
        except Exception:
            _rules_cache[:]=[stamp,{'_broken':True}]
    return _rules_cache[1]
def nfkc(x):
    import unicodedata
    return unicodedata.normalize('NFKC',str(x or '')).strip().lower()
def sender_level(addr,entries):
    """比對到的精確程度：3＝完整信箱、2＝同網域、1＝子網域、0＝沒比對到。cust.com 和 @cust.com 視為相同。"""
    addr=nfkc(addr)
    if '@' not in addr:return 0
    domain=addr.rpartition('@')[2]
    best=0
    for e in entries or []:
        e=nfkc(e)
        if not e:continue
        if '@' in e and not e.startswith('@'):
            if addr==e:best=max(best,3)
        else:
            d=e.lstrip('@')
            if not d:continue
            if domain==d:best=max(best,2)
            elif domain.endswith('.'+d):best=max(best,1)
    return best
def subject_hit(subj,words):
    """中文詞直接比對；英數字詞要整個字相同（避免 PO 比到 report）。"""
    s=nfkc(subj)
    for w in words or []:
        w=nfkc(w)
        if not w:continue
        if re.fullmatch(r'[a-z0-9 ._-]+',w):
            if re.search(r'(?<![a-z0-9])'+re.escape(w)+r'(?![a-z0-9])',s):return w
        elif w in s:return w
    return ''
def decide(row,style=None):
    rules=personal_rules()
    if rules.get('_broken'):rules={}
    addr=nfkc(row.get('address'))
    if rules:
        def hold(reason):
            return dict(id=row['id'],time=row['time'],thread=row.get('thread',''),subject=row.get('subject') or '',
                sender=row.get('sender') or addr or '待確認',types=[],parts=[],action='依規則略過',reason=reason,
                check='依個人回覆規則略過；需要時請自行回覆',plans=[],progress='依規則略過',personalRule=True)
        # 集團或子公司網域也算內部
        if row.get('origin')=='external' and sender_level(addr,rules.get('internalDomains'))>=1:
            row=dict(row,origin='internal')
        always,never=sender_level(addr,rules.get('always')),sender_level(addr,rules.get('never'))
        # 寫得越具體的優先（完整信箱 > 網域 > 子網域）；一樣具體時以「一律不擬」為準
        if never and never>=always:return hold('個人回覆規則：這個寄件人一律不擬回覆')
        if always:
            row=dict(row,_always=True)
        else:
            word=subject_hit(row.get('subject'),rules.get('neverSubject'))
            if word:return hold('個人回覆規則：主旨含「'+word+'」不擬回覆')
            if rules.get('skipInternal') and row.get('origin')=='internal':return hold('個人回覆規則：內部同事的來信不擬回覆')
            if rules.get('skipExternal') and row.get('origin')=='external':return hold('個人回覆規則：外部來信不擬回覆')
    result=_decide(row,style)
    if rules.get('skipForward'):
        result['skipForward']=True
        if '轉發' in result['action']:
            result['plans']=[p for p in result['plans'] if p['kind']!='轉發']
            result['action']='回覆' if result['plans'] else '待確認'
            result['reason']+='（個人回覆規則：不擬轉發草稿）'
    return result
def _decide(row,style=None):
    subj=row.get('subject') or ''
    text=authored(row.get('body') or '')
    text=re.split(r'(?im)^\s*(?:original message|forwarded message|原始信件|轉寄內容|以下是轉寄的郵件|寄件日期|发件日期)\s*[:：]?',text)[0].strip()
    # Treat sign-offs as footer boundaries only with signature/contact evidence below.
    signoff=re.search(r'(?im)^[~～\s]*?(?:thanks|thank you|best regards|regards|謝謝|感謝)[~～!！,.，。 \t]*$',text)
    footer=False
    if signoff and text[:signoff.start()].strip() and re.search(r'(?im)(?:@|電話|傳真|住址|地址|公司|企業|\b(?:FAX|TEL|CORP|LTD)\b)',text[signoff.end():]):
        tail=text[signoff.end():]
        if not re.search(r'(?im)^(?:P\.?S\.?|另請|補充|備註|請協助|提醒|附註)',tail):
            text=text[:signoff.start()].strip()
            footer=True
    body=norm(text)
    sl=norm(subj)
    full=sl+'\n'+body
    addr=row.get('address','').lower()
    domain=addr.rpartition('@')[2]
    lang='中文為主' if len(re.findall('[一-鿿]',text))>=max(1,len(re.findall('[a-zA-Z]+',text))) else '英文為主'
    codes,_=scan(Message(0,'','',subj,'',''),RULES)
    labels,_=classify(subj,CFG,RULES)
    result=dict(id=row['id'],time=row['time'],thread=row.get('thread',''),subject=subj,
        sender=row.get('sender') or addr or '待確認',types=list(labels),parts=sorted(codes),
        action='待確認',reason='',check='核對原信、收件對象及前次往來',plans=[],progress='待確認')
    def soft(reason):
        # 「一定要擬」的寄件人：原本只因為看不出請求、像知會信或像轉述而不擬的，改成擬回覆（安全性的排除不受影響）
        if row.get('_always'):return finish('個人回覆規則：這個寄件人一定要擬回覆','回覆')
        return finish(reason)
    def finish(reason,action='待確認',team=''):
        result.update(reason=reason,action=action)
        if action=='建議歸檔':
            result['check']='先查有無未結待辦及唯一歸檔資料夾；暫留收件匣'
        if '回覆' in action:
            result['check']='確認原信回覆地址與未結事項；價格、交期及規格不得自行承諾'
            result['plans'].append(dict(key=row['id']+'/reply',kind='回覆',subject=subj,
                  to='原信寄件者（核對回覆地址）',style=style_for(style,lang,domain),
                  outline='確認收到需求，列出仍需核對的事項。'+(TASKS[team][0]+'。' if team else '依原信問題逐項核對後再答覆。')))
        if '轉發' in action:
            result['check']='核對內部收件人、轉寄許可與附件範圍'
            result['plans'].append(dict(key=row['id']+'/forward',kind='轉發',subject=subj,
                  to=team+('（人員待確認）' if team=='品保' else '（人員待確認）'),style=style_for(style,'中文為主',''),
                  outline=TASKS[team][1]+' 未核實的資訊留空。'))
        return result
    if row.get('blocked'):return finish('內容受限、寄件來源未核實或無法存取')
    if row.get('truncated'):return finish('內容過長，未完整判讀')
    if not row.get('direct'):return finish('僅列副本或無法確認本人為主要收件人')
    if 'toCount' in row:
        reason=responsibility(row,text)
        if reason:
            result['responsibilityHold']=True
            return finish(reason)
    if not body:return finish('內文空白或只剩引用內容')
    if not domain or not row.get('origin') in ('internal','external'):return finish('無法核實寄件來源')
    if match(r'out of office|auto(matic)?[- ]?(reply|response)|自動回覆|休假通知|無法投遞|undeliverable|delivery status notification',sl) or match(r'^(no[-_.]?reply|mailer-daemon|postmaster)@',addr):
        return finish('自動信件或退信，需檢查是否影響原有待辦')
    if match(r'更改.{0,6}帳號|變更.{0,6}帳戶|匯款|密碼|驗證碼|password|wire transfer|bank (account|details)|payment instructions|(?:不得|請勿|禁止|不可|不要|勿)(?:轉寄|轉發|轉交)|do not forward|confidential',full):
        return finish('涉及敏感資訊或轉寄限制，請人工核對')
    if match(r'^\s*(FW|FWD|轉寄|轉發)\s*:',sl) and not match(r'請|麻煩|please|kindly|can you|could you',body):return soft('轉寄來信沒有明確的新要求')
    no_reply=match(r'無需回[覆復]|不必回[覆復]|不用回[覆復]|請勿回[覆復]|no (?:reply|response) (?:needed|required)|do not reply|no need to reply',body)
    clear=match(r'無需(?:任何)?處理|不需採取行動|毋須處理|no action (?:is )?(?:needed|required)|no further action|for information only|僅供知悉',body)
    reduced=re.sub(r'無需(?:任何)?處理|不需採取行動|毋須處理|無需回[覆復]|不必回[覆復]|不用回[覆復]|請勿回[覆復]|no (?:reply|response) (?:needed|required)|do not reply|no need to reply|no action (?:is )?(?:needed|required)|no further action|for information only|僅供知悉','',body,flags=re.I)
    # 網址裡的 ? 和描述性的「是否」不算詢問（例如報告寫「待確認是否設為隱藏」）
    reduced=re.sub(r'https?://\S+|www\.\S+|(?:待|再|先|需|要)?確認是否|看看?是否|判斷是否|評估是否|檢查是否|不確定是否|不知是否','',reduced,flags=re.I)
    ask=match(r'[?？]|請|麻煩|煩請|可否|能否|是否|需要.{0,5}(確認|提供|協助)|盡快|務必|截止|\b(please|kindly|pls|could you|can you|would you|we need|need your|let us know|must|by tomorrow|deadline|action required|confirm|advise|send us|provide)\b',reduced)
    rfq=match(r'詢價|询价|請.{0,6}報價|索取報價|\bRFQ\b|(?:PLEASE|PLS|KINDLY|YOU|REQUEST FOR|NEED A).{0,18}\b(?:QUOTE|QUOTATION|PRICING|PRICE)\b',body)
    tech=match(r'工程|圖面|圖紙|規格|打樣|可行性|樣品|客製|新開發|新產品|新案|\b(?:drawing[s]?|engineering|specs?|specifications?|samples?|feasibility|custom|prototype|new product)\b',body)
    quality_pattern=(r'客[訴诉退]|客[戶户](?:抱怨|投[訴诉])|不良|退[貨货]|瑕疵|故障|缺陷|不合格|'
                     r'(?<!高)(?:品[質质]|质量)|品保(?:部|異常|問題|確認|協助)|斷[線路]|短路|接觸不良|'
                     r'(?<!high )(?<!high-)(?<![a-z0-9])(?:defect\w*|complaints?|RMA|8D|quality(?!\s+of\s+service)|failures?|non[- ]?conform\w*|short circuit)(?![a-z0-9])')
    quality=match(quality_pattern,body) or match(quality_pattern,sl)
    if match(r'請.{0,10}(?:轉發|轉寄|轉交|轉給|轉請).{0,5}品保',body):quality=True
    ship=match(r'交期|出貨日|到貨日|生管|排程|交貨日|\b(?:lead time|delivery date|ship date|shipping schedule|ETD|ETA)\b',body)
    forward=match(r'請.{0,8}(轉發|轉寄|轉交|轉給|轉達|洽詢|轉請)|\b(?:please|kindly|could you|can you).{0,16}(?:forward|pass (?:it |this )?on|relay|route)\b',body)
    if match(r'暫緩|請忽略|取消|請先不要|不必報價|不用報價|do not (?:quote|send|process)|disregard|on hold|cancel(?:led)?\b',body):
        return finish('有暫緩、取消或否定語句')
    if clear or no_reply:
        if (clear and not footer and not (ask or rfq or quality or forward or ship or tech)
            and not match(r'[?？]|詢價|訂單|異常|交期|待辦|urgent|rfq|order|approval|請|action required',sl)
            and row.get('attachments')==0 and not row.get('flagged',True)
            and not match(r'\b(?:RE|FW|FWD)\s*:|回覆|轉寄',sl)
            and not reduced.strip(' \t\n,。.!！;；，:：')):
            return finish('明示無需處理，無附件、旗標或其他可見要求','建議歸檔')
        return soft('免回覆或知會語句不足以排除其他待辦')
    if ask and match(r'詢價|\bRFQ\b',sl) and match(r'價格|單價|報價|PRICING|PRICE|QUOTATION|QUOTE',body):rfq=True
    if (row['origin']=='internal' and ship and not forward and not quality
        and match(r'生管|交期|工單',full) and match(r'尚未回[覆復]|未回[覆復]|未收到.{0,8}回[覆復]|仍待回[覆復]|尚無回[覆復]',body)):
        return finish('內部來信指出交期資訊仍未回覆，建議向生管追蹤，先確認是否已有後續回信','轉發','生管')
    if quality and not (ask or forward or match(quality_pattern,body)):
        return soft('僅主旨提到品質，請核對本次要求')
    # 報告、分析、週報、電子報這類知會信：沒有直接要你回覆或確認，就不擬回覆草稿（報告裡常引用標題，單獨的問號不算）
    report=match(r'報告|週報|周報|月報|日報|簡報|分析|健檢|摘要|會議記錄|紀要|電子報|公告|通知|newsletter|report|digest|summary|minutes|FYI',sl)
    direct=match(r'請.{0,6}(?:回覆|回复|回信|確認|告知|提供|協助|核准|批准|簽核|回報)|麻煩|煩請|可否|能否|\b(?:please|kindly|could you|can you|would you|let us know|confirm|advise|action required)\b',reduced)
    if report and not (direct or rfq or quality or forward):return soft('看起來是報告或知會，沒有直接要求回覆')
    if not (ask or rfq or quality or forward):return soft('沒有明確請求，不能由主旨、致謝或附件推定結案')
    teams=[t for hit,t in ((tech,'工程'),(quality,'品保'),(ship,'生管')) if hit]
    if quality and match(r'客[訴诉]|客[戶户]抱怨|不良|瑕疵|缺陷|(?:品[質质]|质量)(?:異常|异常|問題|问题)|\b(?:complaints?|defects?|RMA|8D|quality issues?)\b',body+('\n'+sl if ask else '')):
        if forward and match(r'(?:轉發|轉寄|轉交|轉給|轉請|forward).{0,8}(?:工程|生管|engineering|production)',body):
            return finish('品質案件另指定其他部門，請核對轉發對象')
        teams=['品保']
    if len(teams)>1 and not (rfq and tech and not quality and not forward):
        return finish('可能涉及多個部門，需先核對責任人')
    team=teams[0] if teams else ''
    if forward:
        if not team:return finish('有轉寄要求，但部門不明')
        if match(r'請.{0,4}回覆|reply to me|confirm back',body):
            return finish('同時明示回覆及轉寄要求','回覆＋轉發',team)
        return finish('明示轉交要求，並有部門線索','轉發',team)
    if match(r'^(RE|FW|FWD|轉寄|轉發|回覆)\s*:',sl) and not ask and not quality:
        return soft('可能只是轉述先前需求，需核對最新指示')
    if row['origin']=='external':
        if rfq and not quality and (tech or match(r'圖面|規格|打樣|engineering|drawing|specification',sl)):
            return finish('來文有詢價及工程規格需求','回覆＋轉發','工程')
        if quality:return finish('外部來信提及品質異常，需核對是否為客訴','回覆＋轉發','品保')
        if ship and ask:return finish('有交期詢問，需生管核對','回覆＋轉發','生管')
    return finish('本次來文含直接詢問或處理要求','回覆')

def esc(v):return escape(str(v),quote=True)
def page(state):
    import base64,hashlib
    refresh="setInterval(()=>{if(!document.querySelector('details[open]')&&!window.getSelection().toString())location.reload()},15000)"
    sig=base64.b64encode(hashlib.sha256(refresh.encode()).digest()).decode()
    rows=state['rows']
    counts=Counter(r['action'] for r in rows)
    doc="""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none';style-src 'unsafe-inline';base-uri 'none';form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>新信處理建議</title>
<style>
*{box-sizing:border-box}body{background:#f2f5f8;color:#172f42;font:15px/1.65 "Microsoft JhengHei",sans-serif;max-width:1150px;margin:36px auto;padding:0 22px}
header{background:#12364c;color:white;border-radius:14px;padding:22px 28px}h1,h2,p{margin:5px 0}h1{font-size:25px}h2{font-size:17px}nav{display:flex;gap:12px;flex-wrap:wrap;margin:18px 0}
nav a,article,section{background:white;border:1px solid #dfe7eb;border-radius:12px;padding:14px 18px}nav a{color:#20495d;flex:1;min-width:130px;text-decoration:none}a{color:#09665f}b{display:block;font-size:26px}small{color:#536d80}article{margin:12px 0;overflow-wrap:anywhere;border-left:5px solid #15807c}article.pending{border-left-color:#c58428}
em{font-style:normal;color:#086354;font-weight:bold}details{background:#f1f7f8;border-radius:8px;margin:12px 0;padding:10px 14px}summary{cursor:pointer;color:#125a69}section{margin-top:20px}h2,.subject{white-space:pre-wrap}article:target{outline:2px solid #15807c}
</style></head><body><header><h1>新信處理建議</h1>唯讀預覽　｜　尚未建立草稿、寄信或歸檔</header>"""
    doc=doc.replace("default-src 'none';","default-src 'none';script-src 'sha256-"+sig+"';")
    doc+='<script>'+refresh+'</script>'
    doc+=f'<p>最近掃描　{esc(state["at"])}　｜　最近新增　{esc(state.get("added") or "尚無")} 　 · 　累計分析 {state["count"]} 封　 · 　顯示最近 {len(rows)} 封</p>'
    doc+='<p>監控範圍　'+esc(state.get('scope','預設收件匣'))+'</p>'
    doc+='<small>每 15 秒自動更新，展開提綱或選取文字時暫停。<a href="../habits/dashboard.html">檢查監控狀態與寫信習慣</a>。案件進度均待確認。</small><nav>'
    for i,a in enumerate(ACTIONS):
        doc+=f'<a href="#a{i}">{a}<b>{counts[a]}</b></a>'
    doc+='</nav>'
    if not rows:doc+='<section><h2>等待第一封新信</h2>收到新信後，這裡會列出處理建議、理由和草稿準備事項。較早的信件不會回溯分析。</section>'
    for i,a in enumerate(ACTIONS):
        if not counts[a]:continue
        doc+=f'<h2 id="a{i}">{a}（{counts[a]}）</h2>'
        for r in rows:
            if r['action']!=a:continue
            doc+=f"""<article class="{'pending' if i==4 else ''}"><small>{esc(r['time'])}　{esc(r['sender'])}</small><h2>{esc(r['subject'] or '（無主旨）')}</h2>
            <em>{esc(a)}</em>　{esc(r['reason'])}<p>{esc(r['check'])}</p><small>主旨類型　{esc('、'.join(r['types']))}　｜　品號線索　{esc('、'.join(r['parts']) or '待確認')}</small>"""
            for plan in r['plans']:
                doc+=f"""<details><summary>{esc(plan['kind'])}準備　｜　{esc(plan['to'])}</summary><p class="subject">主旨　{esc(plan['subject'])}</p><p>{esc(plan['outline'])}</p><small>{esc(plan['style'])}。送出前須由本人核對。</small></details>"""
            doc+='</article>'
    return doc+'</body></html>'
def save(file,data):
    tmp=file.with_suffix(file.suffix+'.tmp')
    tmp.write_text(data,encoding='utf8')
    tmp.replace(file)
def apply(batch,root=ROOT):
    file=root/'decisions.json'
    state=json.loads(file.read_text('utf8')) if file.exists() else dict(rows=[],count=0,seen={},store=batch['store'])
    if state['store']!=batch['store']:raise ValueError('store mismatch')
    style_path=root.parent/'habits'/'local.json'
    style=json.loads(style_path.read_text('utf8')).get('style') if style_path.exists() else None
    fresh=[]
    for item in batch['items']:
        if item['id'] in state['seen']:
            if item.get('recheck'):
                for i,prior in enumerate(state['rows']):
                    if prior['id']==item['id'] and prior['subject']==item['subject']:
                        state['rows'][i]=decide(item,style)
            continue
        result=decide(item,style)
        if any(p['subject']!=item['subject'] for p in result['plans']):raise ValueError('subject mismatch')
        fresh.append(result)
        state['seen'][item['id']]=item['time']
    if fresh:state['added']=batch['at']
    elif 'added' not in state and state['rows']:state['added']=state['at']
    state.update(at=batch['at'],rows=(fresh+state['rows'])[:100],count=state['count']+len(fresh))
    state['seen']=dict(list(state['seen'].items())[-5000:])
    if fresh or any(x.get('recheck') for x in batch['items']) or not file.exists():save(file,json.dumps(state,ensure_ascii=False))
    state['scope']=batch.get('scope','預設收件匣')
    save(root/'review.html',page(state))
    return state
if __name__=='__main__':
    try:
        apply(json.loads(sys.stdin.buffer.read().decode('utf-8-sig')))
        print('OK')
    except Exception as e:
        print(type(e).__name__)
        sys.exit(1)
