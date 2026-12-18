"""Local-only, bounded rules. Never return original sentences or commercial values."""
import re, sys, json, hashlib, unicodedata
TOPICS={
 '製作可行性':r'可行|製作|制作|生產|生产|試做|打樣|量產|能做|可做|不可做|無法做|feasib|manufactur',
 '技術規格':r'規格|规格|尺寸|圖面|图面|公差|線徑|材質|版本|specification|drawing|tolerance',
 '交期':r'交期|出貨(?!檢驗)|出货(?!检验)|交貨|交货|提前|延後|延期|交付|lead time|ship(?:ping|ped)?\b|delivery',
 '品質原因':r'原因|成因|根因|root cause',
 '改善措施':r'對策|改善|纠正|矯正|重工|補貨|corrective action|containment',
 '成本':r'成本|底價|毛利|進價|采购价|採購價|cost\b|margin',
 '售價':r'報價|报价|售價|售价|單價|单价|price\b|quotation',
 '起訂量':r'(?<![A-Za-z])MOQ(?![A-Za-z])|起訂|起订|最小訂購',
}
CUT=r'(?im)^\s*(?:>|[-_]{4,}|(?:from|sent|to|subject|寄件者|寄件人|发件人|收件者|主旨|原始郵件|原始邮件)\s*[:：]|on .{0,300}wrote:|.{0,100}寫道[:：]|best regards\b|regards\b|此致|報價注意事項|--\s*$)'
PENDING=r'仍在|評估中|确认中|確認中|待覆|尚未|未能|未回覆|預定|預排|評估中|尚需|不確定|僅供參考|暫定|待定|大約|仍需|無法保證|無法承諾|無法確定|無法確認|无法确认|未確認|未确认|未定|待|暫|預[估計]|预计|可能|應該|大概|最快|需[要請再提供]|請|请|缺|若|假如|如果|是否|能否|嗎|吗|[?？]|不確定|無法確認|pending|not yet|estimate|tentative|please|could|would|\bif\b|subject to'
NEG=r'無法|无法|不行|不可|不能|不符|未通過|不通過|做不到|延後|延期|取消|cannot|not feasible|unable|failed|delayed'
POS=r'已確認|已确认|確認可|确认可|可行|可做|可製作|可制作|可以生產|可量產|可出貨|可出货|可提前|已出貨|已出货|已完成|已通過|符合|原因(?:為|是)\S+|對策(?:為|是)\S+|confirmed|feasible|passed|shipped|root cause is'
def analyze(packet):
    text=unicodedata.normalize('NFKC',packet.get('text') or '')[:20000]
    text=re.split(CUT,text,1)[0].strip()
    flags=set()
    if packet.get('blocked') or packet.get('truncated'):
        text=''
        flags.add('文字不可用')
    if packet.get('files') or re.search('附件|附檔|attached|attachment',text,re.I):
        flags.add('附件待核對')
    if not text:flags.add('無有效文字')
    if re.search('保密|內部|内部|勿外傳|不可對外|confidential|internal only',text,re.I):
        flags.add('限內部')
    if re.search('缺少|請提供|请提供|請補|需補|缺件|missing|please provide',text,re.I):
        flags.add('需補資料')
    evidence=[]
    for line,part in enumerate(re.split(r'[。;；!\n]+',text),1):
        if not part.strip():continue
        keys=[k for k,v in TOPICS.items() if re.search(v,part,re.I)]
        if '成本' in keys:flags.update(['限內部','售價待確認'])
        if '售價' in keys:flags.add('售價待確認')
        if not keys:continue
        state='待確認'
        if packet.get('request'):state='提及'
        elif re.search(PENDING,part,re.I):state='待釐清'
        elif len(keys)==1 and not re.search(r'尚無|無法|不得|無法|未|不|否|並非|無法|无法|取消|延期|延後|cannot|unable|failed|delayed|infeasible|unconfirmed|沒有|沒有辦法確認|\bnot\b',part,re.I):
            if re.search(NEG,part,re.I):state='受阻'
            elif re.search(POS,part,re.I) and keys[0] not in ('成本','售價'):state='有明確答覆'
        elif len(keys)==1 and re.search(NEG,part,re.I) and not re.search('未能確認|無法確認|並非|尚未|未必|不一定',part):
            state='受阻'
        for k in keys:
            proof=hashlib.sha256(part.strip().encode()).hexdigest()
            evidence.append([k,state,line,proof])
        if len(evidence)>=48:
            flags.add('超出範圍')
            break
    if not evidence:flags.add('無明確項目')
    if re.search(PENDING,text,re.I) and not packet.get('request'):flags.add('有保留條件或問題')
    if re.search(r'已收到|收悉|收到|noted|received',text,re.I) and not evidence:flags.add('僅收悉或未辨識答覆')
    return dict(flags=sorted(flags),items=evidence[:48])
if __name__=='__main__':
    if sys.platform=='win32':
        import ctypes
        kernel=ctypes.WinDLL('kernel32')
        kernel.SetPriorityClass.argtypes=(ctypes.c_void_p,ctypes.c_uint32)
        kernel.SetPriorityClass(-1,0x4000)
    packet=json.load(sys.stdin)
    result=analyze(packet)
    if packet.get('with7c') and not packet.get('request'):
        try:
            from pathlib import Path
            sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
            from coverage.extract import extract
            result['facts7c']=extract(packet,answer=True)
        except Exception:result['flags'].append('回信缺逐項證據')
    print(json.dumps(result))
