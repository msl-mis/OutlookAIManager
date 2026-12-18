"""7C. Extract local comparison keys only; never save sentences or quote amounts."""
import re,hashlib,unicodedata
from analysis.analyze import TOPICS,CUT,PENDING,NEG,POS

ROUTE={'售價':'業務核價','成本':'業務核價','交期':'生管','起訂量':'業務／生管','技術規格':'工程',
       '製作可行性':'工程','品質原因':'品保','改善措施':'品保','樣品':'工程','認證':'工程','包裝':'工程','其他':'業務核對'}
KEYS={**TOPICS,'售價':TOPICS['售價']+r'|詢價|询价|\b(?:rfq|quote|pricing)\b',
      '技術規格':TOPICS['技術規格']+r'|線長|線規|接頭|長度|顏色|awg\b|hdmi\s*\d',
      '樣品':r'樣品|样品|sample\b','認證':r'認證|认证|rohs|reach\b|certification',
      '包裝':r'包裝|包装|packaging'}
ASK=r'[?？]|請|能否|是否|希望|需求|需要|可否|提供|please|could you|would you|kindly'
DATE=r'(?<!\d)(?:\d{4}[-/.年])?\d{1,2}[-/月]\d{1,2}日?|\d+\s*(?:個工作天|工作日|天|週|周|days?|weeks?)'
SPEC=r'\d+(?:\.\d+)?\s*(?:mm|cm|m\b|awg|pcs|條|米|公尺|芯)|hdmi\s*\d+(?:\.\d+)?'
def key(s):
    return hashlib.sha256(s.encode()).hexdigest()
def extract(item,answer=False):
    if item.get('blocked') or item.get('truncated') or (not answer and not item.get('direct')):
        return {'flags':['原文不可用'],'rows':[]}
    body=unicodedata.normalize('NFKC',item.get('text' if answer else 'body') or '')
    flags=set()
    if len(body)>20000:return {'flags':['超出範圍'],'rows':[]}
    text=re.split(CUT,body,1)[0].strip()
    if not text:flags.add('缺少文字')
    if item.get('attachments') or item.get('files') or re.search('附件|附檔|attach',text,re.I):flags.add('附件待核對')
    out=[]
    if not answer and re.search(r'提前|優化|尽快|盡快|expedite|earlier',text,re.I):
        flags.add('交期改善幅度待核對')
    if not answer and re.search(r'\b[A-Z]{2,}[-_]?[0-9]{3,}',text,re.I):
        flags.add('品號對應待核對')
    def emit(s,i,subject=False):
        kinds=[k for k,v in KEYS.items() if re.search(v,s,re.I)]
        if subject:kinds=[k for k in kinds if not any(r['topic']==k for r in out)]
        if not kinds and not answer and not subject and re.search(ASK,s,re.I):kinds=['其他']
        for t in kinds:
            pat=DATE if t=='交期' else SPEC if t in ('技術規格','起訂量') else None
            values=sorted({key(re.sub(r'\s+','',v.lower())) for v in re.findall(pat,s,re.I)}) if pat else []
            if t=='技術規格' and re.search('線長|公差|尺寸|規格|版本|材質|顏色|specification|drawing',s,re.I):
                flags.add('規格細節待核對')
            state='需求'
            if answer:
                state='待確認'
                if len(kinds)==1 and not re.search(PENDING,s,re.I):
                    if re.search(NEG,s,re.I) and not re.search('並非|未必|不一定',s):state='受阻'
                    elif not re.search(r'未|不|否|尚無|無法|暫|\bnot\b|infeasible|unconfirmed|maybe|估計|預期',s,re.I):
                        if re.search(POS,s,re.I):state='有答覆'
                if (t in ('交期','起訂量') and not values) or (t=='技術規格' and not values and not re.search('符合|通過',s)):
                    if state=='有答覆':state='待確認'
            out.append(dict(topic=t,part=i,proof=key(s),values=values[:8],state=state))
            if len(values)>1:flags.add('多個數值待逐一核對')
    for i,s in enumerate(re.split(r'[。;；!\n]+',text),1):
        if s.strip():emit(s.strip(),i)
        if len(out)>=48:
            flags.add('項目超限')
            break
    if not answer:emit(unicodedata.normalize('NFKC',item.get('subject') or '')[:512],0,True)
    if not out:flags.add('無可識別項目')
    return {'flags':sorted(flags),'rows':out[:64]}
