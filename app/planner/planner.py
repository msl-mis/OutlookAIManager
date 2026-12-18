"""Local, closed-vocabulary drafts. No Outlook or network API."""
import json,sys,sqlite3,re,unicodedata,hashlib
from pathlib import Path
from datetime import date
from contextlib import closing
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from analysis.analyze import CUT
from coverage.extract import extract
from coverage.compare import compare
def norm(s):return unicodedata.normalize('NFKC',s).strip()
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def safe_line(topic,s):
    s=s.strip(' .。')
    if topic=='製作可行性' and re.fullmatch(r'(?:已確認|確認|經確認)?[ ,]*(?:製作可行|可製作|可以製作|可量產|生產可行|可行|manufacturing is feasible)',s,re.I):
        return ('經確認，您詢問的產品可以製作。','We have confirmed that we can manufacture the requested product.')
    if topic=='交期':
        m=re.fullmatch(r'(?:交期|出貨日期?)?[ :]*(?:已確認|確認可|確認|可)?[ ,]*(?:可於|於|可)?(\d{4}[-/年])?(\d{1,2})[/月-](\d{1,2})日?\s*(?:可)?出貨',s)
        if m:
            year,mo,day=m.groups()
            try:date(int(year[:-1]) if year else 2000,int(mo),int(day))
            except ValueError:return
            stamp=(year[:-1]+'/' if year else '')+str(int(mo))+'/'+str(int(day))
            month='Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()[int(mo)-1]
            return (f'經確認，可於 {stamp} 出貨。',f'We can ship on {month} {int(day)}'+(', '+year[:-1] if year else '')+'.')
        m=re.fullmatch(r'交期已確認(?:為)?[ :]*([1-9]\d{0,2})(工作日|天|週)',s)
        if m:
            n,u=m.groups()
            return (f'確認的交期為 {n} {u}。',f'The confirmed lead time is {n} '+{'工作日':'working days','天':'days','週':'weeks'}[u]+'.')
    if topic=='起訂量':
        m=re.fullmatch(r'(?:已確認)?(?:MOQ|最小訂購量|起訂量)(?:已確認)?[ :為]*([1-9]\d{0,6})\s*(?:pcs|條)',s,re.I)
        if m:return (f'最低訂購量為 {m[1]} 條。',f'The minimum order quantity is {m[1]} pieces.')
    if topic=='品質原因':
        m=re.fullmatch(r'(?:已確認)?(?:異常|根本)?原因(?:為|是)(接觸不良|焊接不良|端子鬆脫|包裝破損)',s)
        if m:return ('已確認異常原因為'+m[1]+'。',None)
    if topic=='改善措施':
        m=re.fullmatch(r'(?:改善)?對策(?:為|是)(加強出貨檢驗|更換模具|增加全檢|調整製程|加強包裝)',s)
        if m:return ('針對此問題，改善措施為'+m[1]+'。',None)

def release(packet):
    # Match individual lines to a fixed vocabulary, never quote arbitrary internal text.
    text=re.split(CUT,norm(packet.get('text') or ''),1)[0].strip()
    if packet.get('truncated') or packet.get('blocked') or packet.get('files'):return {}
    out={}
    for i,line in enumerate(re.split(r'[。;；!\n]+',text),1):
        line=line.strip()
        if not line:continue
        for topic in ('製作可行性','交期','起訂量','品質原因','改善措施'):
            pair=safe_line(topic,line)
            if pair:
                out[str(i)]=[topic,digest(line)]
                break
        else:
            if not re.fullmatch(r'(?i)(?:hi|dear|hello)(?: [\w.-]{1,32})?[,!]?|您好[,!]?|謝謝|thanks[,.]?',line):return {}
    return out

def hold(reason):return dict(status=reason,drafts=[])
def plan(c,p):
    if c.execute('SELECT store FROM account').fetchone()!=(p['store'],):return hold('信箱待核對')
    hit=c.execute("""SELECT a.id,a.source,n.detail,v.detail FROM links_d d JOIN cases a ON a.id=d.case_id
      JOIN needs7c n ON n.source=a.source JOIN coverage7c v ON v.case_id=a.id WHERE d.child=?""",(p['trigger'],)).fetchall()
    if len(hit)!=1 or hit[0][1]!=p['source']:return hold('原信關聯待核對')
    cid,src,raw,cv=hit[0]
    a=json.loads(raw)
    if a!=extract(p['original']) or not a['rows']:return hold('原信需求待核對')
    branches=c.execute('SELECT * FROM progress7b WHERE case_id=?',(cid,)).fetchall()
    if not branches or any(row[3]!='sent' for row in branches):return hold('仍有未寄轉發')
    if c.execute("SELECT 1 FROM outgoing WHERE role='E' AND case_id=?",(cid,)).fetchone():return hold('已有正式回覆')
    review=json.loads(cv)

    replies={}
    for _,oid,team,stage,topics,child,received,report in branches:
        if not child:continue
        if not report or child not in p['replies']:return hold('回信待核對')
        packet=p['replies'][child]
        info=json.loads(report)
        if extract(packet,True)!=info.get('facts7c'):return hold('回信證據變動')
        replies[child]=packet
    if not replies or set(replies)!=set(p['replies']):return hold('回信範圍待核對')
    branches=c.execute('SELECT * FROM current7d WHERE case_id=?',(cid,)).fetchall()
    if review['items']!=compare(a,branches)['items']:return hold('比對結果已變動')
    if any('衝突' in x or '多個答覆' in x for x in review['flags']):
        return hold('衝突或內部限制待核對')
    if any(i['status'] in ('答覆衝突','多份答覆待比對','數值差異待核對') for i in review['items']):
        return hold('答覆差異待核對')
    original=p['original']
    question=re.split(CUT,norm(original.get('body') or ''),1)[0]
    if re.search(r'不必回|不要回|無需回|不用回|勿回|勿轉|不得轉|不必轉|僅供參考|do not reply|no reply|do not forward',question,re.I):
        return hold('原信有回覆限制')
    if re.search('到貨|送達|收貨|抵達|到廠|arrival|arrive',question+' '+original.get('subject',''),re.I):
        return hold('到貨日與出貨日待區分')
    if '限內部' in review['flags'] and '售價待確認' not in review['flags']:return hold('內部限制待核對')
    if review['flags'] or review['gaps'] or not review['items']:
        return chase(review,branches)
    english=not re.search('[一-鿿]',original.get('body','')+original.get('subject',''))
    lines=[]
    for item in review['items']:
        if item['status']!='有答覆待覆核' or not item['sources']:return hold('缺少答覆證據')
        for oid,child,idx in item['sources']:
            packet=replies[child]
            proof=release(packet).get(str(idx))
            if not proof or proof[0]!=item['topic']:return hold('答覆用語待核對')
            s=re.split(r'[。;；!\n]+',re.split(CUT,norm(packet['text']),1)[0].strip())[idx-1].strip()
            line=safe_line(item['topic'],s)[int(english)]
            if not line:return hold('語言待核對')
            if line not in lines:lines.append(line)
    if not lines:return hold('尚無可用答覆')
    intro='Hello,\n\n' if english else '您好，\n\n'
    close='\n\nThank you.' if english else '\n\n謝謝。'
    return dict(status='正式回覆待審',drafts=[dict(kind='final',team='',text=intro+'\n'.join(lines)+close)])

QUESTIONS={
'製作可行性':('工程','請確認是否可以製作，如有製程限制，請說明可行的替代方式。'),
'技術規格':('工程','請依原信逐項核對技術規格，列出差異及仍需補充的資料。'),
'交期':('生管','請確認可承諾的出貨日期，如無法符合需求，請提供最早可行日期。'),
'起訂量':('生管','請確認最低生產數量及單位，供業務核對起訂量。'),
'品質原因':('品保','請補充已核實的異常原因及影響範圍。'),
'改善措施':('品保','請補充改善措施、執行進度及驗證結果。'),
'樣品':('工程','請確認樣品製作條件及所需時間。'),
'認證':('工程','請確認能否符合原信要求的認證及可提供的證明。'),
'包裝':('工程','請核對原信的包裝要求及可行性。')}
def chase(review,branches):
    groups={}
    waiting=set()
    for _,oid,team,stage,topics,child,*_ in branches:
        if not child:waiting.update(json.loads(topics or '[]'))
    for i in review['items']:
        k=i['topic']
        if k not in QUESTIONS or k in waiting or i['status']=='有答覆待覆核':continue
        team,q=QUESTIONS[k]
        if q not in groups.setdefault(team,[]):groups[team].append(q)
    if not groups:return hold('售價、附件或其他證據待核對')
    drafts=[dict(kind='forward',team=t,text=t+'同仁好，\n\n原信還有以下事項需要確認，麻煩協助補充。\n'+'\n'.join(f'{j}. {q}' for j,q in enumerate(qs,1))+'\n\n謝謝。') for t,qs in groups.items()]
    return dict(status='內部追問待審',drafts=drafts)
if __name__=='__main__':
    try:
        if sys.platform=='win32':
            import ctypes
            k=ctypes.WinDLL('kernel32')
            k.SetPriorityClass.argtypes=(ctypes.c_void_p,ctypes.c_uint32)
            k.SetPriorityClass(-1,0x4000)
        with closing(sqlite3.connect((ROOT/'cases/cases.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=.4)) as db:
            db.execute('BEGIN')
            print(json.dumps(plan(db,json.load(sys.stdin))))
    except Exception:sys.exit(1)
