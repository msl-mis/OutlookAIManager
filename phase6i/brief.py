"""6I engineering digest. Inputs are local typed facts, never mail prose."""
import re,json,sys
from decimal import Decimal
from collections import defaultdict

VERSIONS=('HDMI 版本','DP 版本','USB 版本','LAN 等級')
FEATURES={'彈片':r'彈片|弹片|leaf[ _-]*spring|spring[ _-]*(?:contact|tab|finger|plate)',
          '外殼':r'外殼|外壳|shell|housing','接頭':r'接頭|连接器|connector','模具':r'模具|mould|mold'}
SHAPES=r'雙彈片|單彈片|双弹片|单弹片|雙片|單片|單爪|雙爪|長型|短型|直式|彎式|直角|single|double|dual|straight|right[ -]angle'
def features(text):
    if re.search(r'取消|不含|無需|更正|改為|禁止|無彈片|不使用|未定|\b(?:no|not|obsolete|without|instead|ignore)\b',text,re.I):return []
    ans=[]
    for k,p in FEATURES.items():
        m=re.search(r'(?:('+SHAPES+r')\s*(?:'+p+r')|(?:'+p+r')\s*[:：=_-]?\s*('+SHAPES+r'|(?:TYPE|樣式|型式|款式|款|型)\s*[:=_-]?\s*[A-Z0-9]{1,8}(?![A-Z0-9])|[A-Z0-9]{1,4}[型款]))',text,re.I)
        if m:ans.append((k,(m[1] or m[2]).upper()))
    return ans

def distinct(values):
    result={}
    for value in values:
        s=re.sub(r'\s+',' ',str(value)).strip()[:80]
        if s:result.setdefault(re.sub(r'\s+','',s).upper(),s)
    return list(result.values())
def version(key,value):
    if key=='LAN 等級':return 'Cat '+re.sub(r'(?i)^cat(?:egory)?[\s.-]*','',value).upper()
    return re.sub(r'(?i)^(HDMI|DP|Display\s*Port|USB)[\s:-]*(?:版本|version|ver\.?|v)?[\s:-]*',key.split()[0]+' ',value)
def count(v):
    m=re.fullmatch(r'(?i)(\d+(?:\.\d+)?)\s*k\s*pcs?\.?',v)
    if m and Decimal(m[1])*1000%1==0:return f'{int(Decimal(m[1])*1000):,} pcs'
    return v
def compare(docs):
    common=[];diff=[];audit=[];check=[]
    for key in (*FEATURES,*VERSIONS,'線規','材料','屏蔽','端子或接頭','圖號','版本'):
        by=[]
        for d in docs:
            vals=distinct(e['value'] for e in d['facts'] if e['key']==key)
            if key in VERSIONS:vals=distinct(version(key,v) for v in vals)
            by.append(vals)
        if not any(by):continue
        label='圖面版次' if key=='版本' else key
        detail='；'.join('附件'+str(d['i'])+' '+('、'.join(v[:3]) or '未擷取') for d,v in zip(docs,by))
        audit.append(label+'　'+detail)
        if not all(by):continue
        if len({tuple(sorted(x.upper().replace(' ','') for x in v)) for v in by})==1:
            if key in VERSIONS+('材料','線規','端子或接頭') and len(by[0])==1:common.append(by[0][0])
        else:diff.append(label+'標示不同，'+detail+'。')
    for key in FEATURES:
        sig=[set(d.get('shapes',{}).get(key,[])) for d in docs]
        if all(sig) and len({tuple(sorted(s)) for s in sig})>1:
            check.append(key+'圖塊的幾何資料不同，請核對實際樣式與材料。')
    return common,diff,check,audit+check

def make(data):
    fields=data.get('fields') or {}
    docs=data.get('docs') or []
    rows=data.get('rows') or []
    fb=data.get('confirmed') or {}
    multiple=len(docs)>1
    def vals(k):return distinct(fields.get(k) or [])
    specs=[];asks=[];findings=[]
    common,diff,check,audit=compare(docs) if docs else ([],[],[],[])
    protocols=[]
    for k in VERSIONS:
        v=distinct(version(k,w) for w in vals(k))
        protocols.extend(v)
        if len(v)>1:asks.append('請核對各款適用的'+k+'。')
        if v:
            for d in docs:
                others=distinct(version(k,e['value']) for e in d['facts'] if e['key']==k)
                if others and {x.upper() for x in others}!={x.upper() for x in v}:
                    findings.append(f"附件{d['i']} 標示"+'、'.join(others[:3])+'，請核對與來信版本的差異。')
    hdmi=any('HDMI' in v.upper() for v in vals('產品線索')+vals('接頭或介面')+protocols)
    if fb.get('hdmi') and not vals('HDMI 版本'):protocols.append('HDMI '+fb['hdmi']+'（工程回饋）')
    if protocols:specs.extend(protocols)
    else:specs.extend(vals('產品線索')[:2])
    if hdmi and not any('HDMI' in p.upper() for p in protocols) and any('HDMI' in x.upper() for x in vals('接頭或介面')):asks.append('請核對適用的 HDMI 規格版本。')
    for k,label in [('品號','料號'),('線長候選','線長'),('線規','線規'),('材料','材料'),('詢價數量','詢價量'),('數量（用途待確認）','來信數量（用途待確認）'),('年用量','年用量'),('每批數量','每批'),('樣品需求','樣品'),('要求交期','交期')]:
        vs=vals(k)
        if vs:specs.append(label+' '+'、'.join(count(v) for v in vs[:4])+('等' if len(vs)>4 else ''))
    if multiple:
        if fb.get('spring'):findings.append('依工程回饋，兩款的彈片樣式不同，請確認是否影響材料、模具共用及成本。')
        findings.extend(diff[:3]+check[:2])
        if not (check or fb.get('spring') or any('彈片' in x for x in diff[:3])):
            findings.append('請比對各圖的'+('彈片、外殼及接頭' if hdmi else '結構及用料')+'，確認哪些差異會影響報價。')
        if common:
            matched=[v for v in common if v.upper() not in ' '.join(specs).upper()]
            if matched:findings.append('各圖均有標示 '+'、'.join(matched[:3])+'。')
        if len(vals('數量（用途待確認）')+vals('詢價數量'))==1:
            asks.append('數量是各款分別計算或合計，待業務確認。')
    elif docs:
        doc=docs[0]
        keyvals=[]
        for k in (*VERSIONS,*FEATURES,'線規','材料','端子或接頭','圖號'):
            vs=distinct(e['value'] for e in doc['facts'] if e['key']==k)
            if len(vs)==1 and vs[0].upper() not in ' '.join(specs).upper():keyvals.append(k+' '+vs[0])
        if keyvals:findings.append('圖面標示（請核對）　'+'、'.join(keyvals[:4])+'。')
    if any(not d.get('ok',True) for d in docs):asks.append('部分圖檔未能解析，請核對原件。')
    if len(diff)>3:asks.append('另有其他標示差異，請逐圖核對。')
    # Keep only actionable cross-checks. Never forward handles or raw geometry.
    groups=defaultdict(dict)
    for r in rows:
        if r['k'] not in ('wire','bom','dim','color','process') or r.get('ocr'):continue
        if r['k']=='dim' and '待確認' in r['key']:continue
        groups[r['k'],r['key']].setdefault(r['v'],r.get('index'))
    for (kind,key),parts in groups.items():
        if len(parts)<2:continue
        detail='；'.join(f'附件{i} {v}' for v,i in list(parts.items())[:2])
        findings.append(key+' 有不同標示，'+detail+'，請核對適用部位及版次。')
    other=data.get('other') or []
    for label in (*VERSIONS,'線規','材料','線長候選'):
        seen=distinct(e['value'] for e in other if e['key']==label and 'OCR' not in e['loc'])
        if seen and not all(x in vals(label) for x in seen):
            findings.append('其他附件'+label+'　'+'、'.join(seen[:3])+'，請核對適用款式。')
    if not docs and not findings:return dict(text='',audit=audit)
    if len(findings)>5:findings=findings[:5]+['其餘差異請核對原圖。']
    lines=['工程同仁好，','麻煩協助評估本案製作可行性及報價。']
    if specs:lines.append('來信需求　'+'、'.join(specs))
    if findings:lines.append(('圖面比對' if multiple else '圖面重點')+'\n'+'\n'.join('・'+s for s in findings))
    if asks:lines.append('\n'.join(dict.fromkeys(asks)))
    lines.append(('請分款提供' if multiple else '請提供')+'材料及加工成本、模具需求、樣品與量產交期。若資料不足，請先列出待補項目。')
    lines.append('謝謝。')
    return dict(text='\n\n'.join(lines),audit=audit)
if __name__=='__main__':
    print(json.dumps(make(json.load(sys.stdin)),ensure_ascii=True))
