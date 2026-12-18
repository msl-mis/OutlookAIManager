"""6A: passive RFQ extraction. No Outlook, network, attachment or model access."""
import re
import unicodedata


REQUEST=r'詢價|询价|請.{0,12}(?:報價|报价|估價|提供單價)|麻煩.{0,12}報價|報價(?:需求|請求)|(?<![a-z])(?:rfq|request for (?:a )?quot(?:e|ation)|(?:please|pls|kindly|could you|can you|we need|we request).{0,35}?\b(?:quote|quotation|pricing|prices?)\b)'
CANCEL=r'取消|暫緩|不(?:必|用|需)報價|無需報價|請忽略|請勿報價|請先不要|no (?:quote|quotation|action|response) (?:is )?(?:needed|required)|do not (?:quote|reply|process)|disregard|on hold|cancel(?:led|ed)?\b'
SENSITIVE=r'不得轉寄|禁止轉發|請勿轉寄|請勿轉發|機密|保密|匯款|密碼|驗證碼|password|bank account|payment instructions|confidential|do not forward|out of office|自動回覆|undeliverable'
PRODUCTS={
 'Power Cord':r'power\s*cords?|電源線',
 'USB Cable':r'usb(?:[\s-]*(?:type[\s-]*)?[abc])?(?:\s*\d\.\d)?(?:\s*(?:cables?|線材|線))?',
 'HDMI / DP Cable':r'hdmi|display\s*port|(?<![a-z])dp\s*(?:cables?|線)',
 'LAN Cable':r'lan\s*(?:cables?|線)|ethernet|cat\.?\s*[5678](?:e|a)?(?!\d)|網路線',
 'Fiber Optic Cable':r'fiber[- ]?optic|fibre[- ]?optic|光纖',
 'Wire Harness':r'wire\s*harness|wiring\s*harness|線束'}
NUMBER=r'(?<![a-z0-9.,])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?\s*[kK萬万]?'
UNIT=r'(?:pcs?\.?|pieces?|sets?|條|条|組|套|個|件|支)'
ANNUAL=r'年用量|年需求(?:量)?|年採購量|預估年量|annual(?:\s+(?:usage|volume|demand|qty|quantity|forecast))?|yearly|(?<![a-z])eau(?![a-z])'
MOQ=r'MOQ|minimum order (?:quantity|qty)|最低訂購量|最小訂購量|起訂量'
MONTHLY=r'月用量|月需求量|月採購量|monthly(?:\s+(?:usage|demand|volume|qty|quantity))?'
SAMPLE=r'樣品(?:數量)?|样品|samples?(?:\s+qty)?'
ORDER=r'單次(?:採購量|訂購量|數量)?|每批|每次|每筆|每單|每張訂單|每次下單|lot size|order (?:qty|quantity)|per (?:order|shipment|lot)'
VOLUME=r'詢價數量|數量|数量|qty|quantity|quote for'
DATE=r'(?:\d{4}[-/.年])?\d{1,2}[-/.月]\d{1,2}日?|(?:本|下|這)?(?:星期|週|周)[一二三四五六日天]|今天|明天|明日|後天|today|tomorrow|(?:next |this )?(?:mon|tues?|wed|thu(?:rs)?|fri|sat|sun)(?:day)?\b|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}'
FIELDS={
 'HDMI 版本':r'(?<![a-z0-9])HDMI[\s:-]*(?:版本|version|ver\.?|v)?[\s:-]*[12]\.\d[a-b]?(?![a-z0-9]|\.\d|\s*(?:mm|cm|m|米|公尺|公分|毫米)(?![a-z]))',
 'DP 版本':r'(?<![a-z0-9])(?:DP|Display\s*Port)[\s:-]*(?:版本|version|ver\.?|v)?[\s:-]*[12]\.\d[a-b]?(?![a-z0-9]|\.\d|\s*(?:mm|cm|m|米|公尺|公分|毫米)(?![a-z]))',
 'LAN 等級':r'(?<![a-z0-9])Cat(?:egory)?[. -]*[5678](?:[ea]|\.[12])?(?![a-z0-9]|\.\d)',
 'USB 版本':r'USB\s*[1234]\.\d(?:\s*Gen\s*\d(?:x\d)?)?',
 '版本':r'\bREV(?:ISION)?[.: ]+[a-z0-9._-]{1,12}|版本[: ]*[A-Z0-9.-]{1,12}',
 '圖號':r'(?:圖號|drawing\s*(?:no\.?|number|#)|dwg\.?\s*(?:no\.?|#)?)[: ]*[A-Z0-9][A-Z0-9._/-]{2,40}',
 '品號':r'(?<![a-z0-9])CAS-[a-z0-9]+-[a-z0-9./_-]+|(?:客戶品號|品號|料號|型號|part\s*(?:no\.?|number|#)|p/n)\s*[:#-]?\s*[a-z0-9][a-z0-9._/-]{2,45}',
 '線長候選':r'(?<![a-z0-9.])\d+(?:\.\d+)?\s*(?:mm|cm|m|公尺|公分|毫米|米|ft|meters?)(?![a-z])(?:\s*(?:±|\+/-)\s*\d+(?:\.\d+)?\s*(?:mm|cm|m|%)?)?',
 '線規':r'\d{1,2}\s*awg(?:\s*[x×*]\s*\d+\s*[cp])?|awg\s*#?\d{1,2}',
 '接頭或介面':r'(?:usb[\s-]*(?:type[\s-]*)?[abc]|type[\s-]*[abc]|rj[\s-]*45|hdmi|displayport|lc/sc|micro usb)(?![a-z])(?:\s*(?:female|male|公頭|母頭))?',
 '顏色線索':r'黑色|白色|紅色|藍色|灰色|黃色|綠色|\b(?:black|white|red|blue|gr[ae]y|yellow|green)\b',
 '電氣規格線索':r'(?<![a-z0-9.])\d+(?:\.\d+)?\s*(?:vac|vdc|volts?|amps?|ohms?|Ω|ma|v|a)(?![a-z0-9])',
 '包裝線索':r'單條包裝|獨立包裝|散裝|捲裝|貼標|標籤|individual(?:ly)? pack(?:ing|ed)?|bulk pack(?:ing)?|polybag',
 '材料':r'(?<![a-z])(?:PVC|TPE|PUR|TPU|LSZH|XLPE|FEP|PTFE)(?![a-z])',
 '認證或環境規格':r'(?<![a-z])(?:UL(?:\s*\d{3,5})?|VDE|PSE|RoHS|REACH|IP\d{2}|CSA|CE)(?![a-z])',
 '目標價格':r'(?:目標(?:單價|價格|價)|target\s*(?:price|cost))\s*(?:is|為|:)?\s*(?:USD|NT\$|US\$|EUR|CNY|\$)?\s*\d+(?:\.\d+)?(?:\s*(?:USD|EUR|CNY|元|/pc))?',
 '樣品需求':r'樣品(?:交期|需求|時間|費用|數量)?|打樣|sample(?:s|\s+(?:lead\s*time|cost|delivery))?'
}
def hit(pattern,s):
    return re.search(pattern,s,re.I)

def amounts(line):
    # Match explicit labels before free-standing quantities. Never convert EAU to order qty.
    used=[]
    for label,pattern in [('最低訂購量',MOQ),('月用量',MONTHLY),('年用量',ANNUAL),('樣品數量',SAMPLE),('每批數量',ORDER),('詢價數量',VOLUME)]:
        for m in re.finditer('(?:'+pattern+r')\s*(?:(?:is|of|為|約|預估|約為|about|approx\.?|:|=|需|需要)\s*){0,3}('+NUMBER+r')\s*('+UNIT+r')?(?![a-z0-9/%.-])',line,re.I):
            if any(a<=m.start(1)<b for a,b in used):continue
            if label=='詢價數量' and hit(r'^\s*(?:'+UNIT+r'\s*)?(?:/\s*(?:year|yr|年|month|月)|per (?:year|month|order|shipment)|annually|samples?)',line[m.end():]):continue
            if hit(r'^\s*(?:days?|weeks?|天|週|月|年|元|價格|月底)',line[m.end():]):continue
            used.append(m.span())
            yield label,m.group(0).strip()
    for m in re.finditer(NUMBER+r'\s*'+UNIT+r'(?![a-z])',line,re.I):
        if any(a<=m.start()<b for a,b in used):continue
        tail=line[m.end():]
        suffix=hit(r'^\s*(?:/\s*(?:year|yr|年|month|月)|per year|per month|annually|monthly|'+ORDER+'|'+SAMPLE+')',tail)
        label='數量（用途待確認）'
        if suffix:
            label='月用量' if hit('month|月',suffix[0]) else '每批數量' if hit(ORDER,suffix[0]) else '樣品數量' if hit(SAMPLE,suffix[0]) else '年用量'
        elif hit(r'報價|詢價|\bquote\b|RFQ',line[:m.start()]):label='詢價數量'
        yield label,m[0]+(suffix[0] if suffix else '')

def analyze(item,authored,technical=False):
    if (item.get('blocked') or item.get('truncated') or not item.get('direct')
        or item.get('origin') not in ('internal','external')
        or hit(r'^(?:no[-_.]?reply|postmaster|mailer-daemon)@',item.get('address',''))):
        return
    norm=lambda s:unicodedata.normalize('NFKC',s or '').strip()
    subj=norm(item.get('subject'))
    body=norm(authored(item.get('body') or ''))
    body=re.split(r'(?im)^\s*(?:original message|forwarded message|原始信件|轉寄內容|以下是轉寄的郵件|寄件日期|发件日期|--\s*$|(?:best regards|regards|thanks|thank you|謝謝|感謝)[,!.。~ ]*$)',body)[0].strip()
    if hit(SENSITIVE,subj+'\n'+body) or hit(CANCEL,subj+" "+body):return
    active=hit(REQUEST,body)
    if not technical and not active and (not hit(REQUEST+'|報價|报价|quotation',subj) or hit(r'^(?:re|fw|fwd|回覆|轉寄|轉發)\s*:',subj)):return
    data={}
    warnings=[]
    def add(k,v,where):
        row=data.setdefault(k,{})
        if len(row)>=12:
            warnings.append('欄位項目較多，請核對完整原信')
            return
        row.setdefault(v,where)
    if not active:warnings.append('僅主旨有詢價線索，本次是否要求報價待確認')
    if item.get('attachments'):warnings.append('有附件，6A 未解析圖面與附件，請對照原檔')
    for n,line in enumerate([subj]+body.splitlines()):
        where='主旨' if not n else f'本次內文第 {n} 行'
        if not line.strip():continue
        if hit(r'不需要|無需|不用|取消|改為|修改|更正|不含|非必要|not required|instead of|without|no need|do not|not needed',line):
            warnings.append(where+'含否定或變更，該行規格請人工核對')
            continue
        for product,pattern in PRODUCTS.items():
            if hit(pattern,line):add('產品線索',product,where)
        for k,p in FIELDS.items():
            for match in re.finditer(p,line,re.I):
                value=match[0].rstrip('.')
                if k in ('HDMI 版本','DP 版本','LAN 等級','USB 版本') and hit(r'不是|並非|不支援|不適用|舊版|不採用|\b(?:not|obsolete|ignore|except|replace)\b',line):continue
                if k=='品號' and not re.search(r'\d',value):continue
                if k=='線長候選' and hit(r'(?:外徑|直徑|間距|厚度|OD|pitch|diameter|Ø)\s*[:=]?\s*$',line[:match.start()]):continue
                add(k,value,where)
        for k,v in amounts(line):add(k,v,where)
        for m in re.finditer(DATE,line,re.I):
            left=line[max(0,m.start()-65):m.start()]
            if hit(r'(?:交期|交貨|出貨|到貨|deliver\w*|ship\w*)[^,。;]{0,16}$',left):
                add('要求交期',m[0],where)
            elif hit(r'(?:截止|期限|最晚|deadline|due|by|before|不晚於|請於|請在)\s*[:為]?\s*$',left) or hit(r'^\s*前.{0,10}(?:報價|回覆|提供)',line[m.end():]):
                add('回覆期限線索',m[0],where)
    if len(data.get('詢價數量',{}))>1:
        warnings.append('多個詢價數量，請核對是否分階報價，勿加總')
    if len(data.get('品號',{}))>1 or len(data.get('產品線索',{}))>1:
        warnings.append('可能涉及多項產品，請逐項核對品號與規格的對應關係')
    for k in ('線長候選','年用量','每批數量','回覆期限線索','要求交期','目標價格'):
        if len(data.get(k,{}))>1:warnings.append(k+'有多個寫法或數值，請確認適用品項與版本')
    missing=[k for k in ('產品線索','品號','詢價數量','每批數量','年用量','樣品需求','目標價格','要求交期','回覆期限線索') if not data.get(k)]
    return dict(fields=data,missing=missing,warnings=list(dict.fromkeys(warnings)),status='待確認')

def render(r):
    lines=['6A 詢價文字摘要 ｜ 待確認','僅列文字線索，未核對附件。相對日期沿用原文，數量用途需分開確認。','']
    for k,values in r['fields'].items():
        lines.append(k+'　'+'、'.join(f'{v}〔{src}〕' for v,src in values.items()))
    if r['missing']:lines.extend(['','文字未明確辨識，待確認','、'.join(r['missing'])])
    if r['warnings']:lines.extend(['','需核對']+['• '+v for v in r['warnings']])
    return '\n'.join(lines)

