"""Evidence checks for a single new message. No Outlook calls."""
from collections import defaultdict
from decimal import Decimal
import re,unicodedata

LABELS={'Y':'年用量','B':'每批數量','Q':'最低訂購量','L':'線長','T':'長度公差','G':'線規','U':'USB 版本','R':'文件版本','M':'材料','I':'防護等級','C':'接頭或介面','P':'品號','D':'圖號','V':'額定電壓線索','A':'電流線索'}
GUIDE={'L':'請確認最終線長、量測起訖及公差。','T':'請確認公差與適用尺寸。','G':'請確認每組芯線的 AWG 與芯數。','U':'請確認傳輸版本及速率要求。','R':'請確認適用的最新核准版本。','M':'請確認材料適用的部位與替代限制。','I':'請確認測試條件及配接狀態。','C':'請分別核對兩端接頭、公母及料號。','V':'請確認額定電壓、測試電壓與交直流條件。','A':'請確認額定電流及測試條件。'}
MAP={'線長候選':'L','線規':'G','USB 版本':'U','版本':'R','材料':'M','認證或環境規格':'I','接頭或介面':'C','品號':'P','圖號':'D'}
UNITS={'MM':1,'毫米':1,'CM':10,'公分':10,'M':1000,'米':1000,'公尺':1000,'METER':1000,'METERS':1000,'FT':Decimal('304.8')}
NUM=r'\d+(?:\.\d+)?'
DIM='('+NUM+r')\s*(MM|CM|METERS?|M|FT|公尺|公分|毫米|米)'
def fmt(x):return format(Decimal(x).normalize(),'f')
def canon(k,v):
    s=unicodedata.normalize('NFKC',v).upper().strip()
    code=MAP.get(k)
    if code=='L':
        m=re.fullmatch(DIM+r'(?:\s*(?:±|\+/-)\s*('+NUM+r')\s*(MM|CM|M|%)?)?',s)
        if m:
            yield 'L',fmt(Decimal(m[1])*UNITS[m[2]])+'mm'
            if m[3]:
                if m[4]=='%':yield 'T',fmt(m[3])+'%'
                else:yield 'T',fmt(Decimal(m[3])*UNITS[m[4] or m[2]])+'mm'
    elif code=='G':
        m=re.search(r'\d{1,2}',s)
        if m:yield code,m[0]+'AWG'
    elif code=='I':
        if re.fullmatch(r'IP\d{2}',s):yield code,s
    elif code=='C':
        s=re.sub(r'[\s-]|TYPE','',s)
        yield code,s
    elif code in ('P','R','D'):
        yield code,re.sub(r'^(?:客戶品號|品號|料號|型號|PART\s*(?:NO|NUMBER|#)|P/N|REVISION|REV|版本|圖號|DRAWING\s*(?:NO|NUMBER|#)|DWG(?:\.?\s*NO)?)[.:# ]*','',s)
    elif code:yield code,s.replace(' ','')
    elif k=='電氣規格線索':
        m=re.fullmatch('('+NUM+r')\s*(V|VDC|VAC|VOLTS?|A|MA|AMPS?)',s)
        if m:
            if m[2].startswith('V'):yield 'V',fmt(m[1])+('V' if m[2].startswith('VOLT') else m[2])
            else:yield 'A',fmt(Decimal(m[1])/(1000 if m[2]=='MA' else 1))+'A'

def quantity(value):
    m=re.search(r'(?<![0-9.])(\d[\d,]*(?:\.\d+)?)\s*([K萬万]?)\s*(PCS?\.?|PIECES?|條|条|個|件|支|套|組|SETS?)?',value.upper())
    if not m:return None
    unit=m[3] or ''
    if not unit:return None
    return Decimal(m[1].replace(',',''))*{'K':1000,'萬':10000,'万':10000}.get(m[2],1),('PCS' if unit.startswith('P') else unit)

def assess(job):
    groups=defaultdict(lambda:defaultdict(dict))
    raw=defaultdict(list)
    alerts=[]
    candidates={}
    signals={}
    fields=job.get('fields') or {}
    def record(k,v,source,group):
        for code,val in canon(k,v):
            if val:groups[code][group].setdefault(val,(source,v))
        if k in ('尺寸候選','表列數量（用途待確認）','認證或環境規格','產品線索','年用量','每批數量','詢價數量','最低訂購量','目標價格','要求交期','樣品數量','回覆期限線索'):
            raw[k].append((source,v))
    for k,values in fields.items():
        for v,src in values.items():record(k,v,src,'信件' if src!='主旨' else '主旨')
    ocr=[]
    tentative=defaultdict(dict)
    for e in job.get('evidence') or []:
        source=f"附件 {e['index']} {e['loc']}"
        if e['loc'].startswith('6C OCR'):
            if e['key'] in MAP or e['key']=='尺寸候選':ocr.append((source,e['value']))
            for code,val in canon(e['key'],e['value']):
                tentative[code].setdefault(val,(source,e['value']))
            continue
        record(e['key'],e['value'],source,'附件'+str(e['index']))
    def evidence(items):
        return '；'.join(f'{src}「{v}」' for src,v in list(dict.fromkeys(items))[:6])
    def distinct(code):return {v for row in groups.get(code,{}).values() for v in row}
    def detail(code):
        return evidence([row[val] for row in groups[code].values() for val in row])
    multi=len(distinct('P'))>1 or len(distinct('D'))>1 or len(set(v for _,v in raw['產品線索']))>1
    if multi:
        alerts.append('品項對應待確認｜可能有不同品號、圖號或產品。請先區分成品、零件及替代規格。'+('；'.join(filter(None,[detail('P'),detail('D'),evidence(raw['產品線索'])]))))
    for code,guide in GUIDE.items():
        bysrc=groups.get(code,{})
        vals=distinct(code)
        if not vals:continue
        sets=[set(row) for row in bysrc.values()]
        if code not in ("M","C","V","A") and len(sets)>=2 and all(len(v)==1 for v in sets):
            signals[code]=[next(iter(v)) for v in sets][:6]
        if len(vals)<2:
            if len(bysrc)>=2 and code=='L':
                alerts.append('線長數值相符｜換算為 '+next(iter(vals))+'。仍需核對品項與公差。'+detail(code))
            continue
        if len(sets)>1 and all(s==sets[0] for s in sets):continue
        ambiguous=multi or len(sets)<2 or any(len(s)>1 for s in sets) or code in ('M','C','V','A')
        title='多值待核對' if ambiguous else '跨來源差異'
        note=f'{title}｜{LABELS[code]}。{detail(code)}。{guide}'
        if not ambiguous:candidates[code]=note
        else:alerts.append(note)
    for code,items in tentative.items():
        if code not in GUIDE or not distinct(code):continue
        if set(items)-distinct(code):
            alerts.append('OCR 疑似差異，待對照原圖｜'+LABELS[code]+'。'+detail(code)+'；'+evidence(items.values())+'。不可僅憑 OCR 決定規格。')
    if multi:signals.clear()
    if not multi:
        for k,tag in [('年用量','Y'),('每批數量','B'),('最低訂購量','Q')]:
            totals=defaultdict(dict)
            for src,v in raw[k]:
                qty=quantity(v)
                if qty is not None:totals[qty[1]].setdefault(qty[0],(src,v))
            for unit,row in totals.items():
                if len(row)>1:
                    candidates[tag]='同用途數量有差異｜'+k+'。'+evidence(row.values())+'。請確認適用期間、品項及級距。'
                    signals[tag]=[fmt(x)+'pcs' if unit=='PCS' else fmt(x) for x in list(row)[:6]]
    if raw['尺寸候選']:
        alerts.append('尺寸歸屬待確認｜未明示線長，不直接比較。'+evidence(raw['尺寸候選']))
    if ocr:
        alerts.append('辨識待確認｜OCR 候選值不作為確定規格。請比對原始標線及單位。'+evidence(ocr))
    if job.get('partial'):alerts.append('資料不完整｜附件、OCR、隱藏欄位、公式或截斷內容需對照 6A–6C 摘要及原件。')
    if raw['表列數量（用途待確認）']:
        alerts.append('用量待確認｜表列數量未當作採購量。'+evidence(raw['表列數量（用途待確認）']))
    if len(raw['詢價數量'])>1:
        alerts.append('分階報價｜逐一核對各級距，不加總。'+evidence(raw['詢價數量']))
    if raw['年用量'] and not raw['每批數量']:
        alerts.append('採購批量待確認｜年用量不能代替單次下單量。'+evidence(raw['年用量']))
    if raw['最低訂購量']:
        minimum=[(quantity(v),src,v) for src,v in raw['最低訂購量']]
        for key in ('每批數量','詢價數量'):
            if not raw[key]:continue
            for src,v in raw[key]:
                qty=quantity(v)
                if len(minimum)!=1 or not minimum[0][0] or not qty or qty[1]!=minimum[0][0][1] or multi:
                    alerts.append('MOQ 對應或單位待確認｜'+evidence(raw['最低訂購量']+[(src,v)]))
                elif qty[0]<minimum[0][0][0]:
                    alerts.append(key+'低於 MOQ｜請確認適用門檻、例外條件及價格。'+evidence(raw['最低訂購量']+[(src,v)]))
    for k in ('目標價格','要求交期','回覆期限線索'):
        if len(set(v for _,v in raw[k]))>1:alerts.append(k+'有不同表述，請核對用途與適用日期。'+evidence(raw[k]))
    if raw['回覆期限線索'] and not raw['要求交期']:alerts.append('期限用途｜回覆期限不可視為出貨承諾。'+evidence(raw['回覆期限線索']))
    if raw['認證或環境規格']:
        alerts.append('認證待確認｜文字提及不代表有合格證明，請確認適用範圍。'+evidence(raw['認證或環境規格']))
    if job.get('rfq') and not fields.get('詢價數量') and not fields.get('每批數量'):
        alerts.append('報價數量未在來文中明確辨識，請查附件並核對報價級距。')
    if not job.get('rfq'):alerts.append('僅有附件或技術線索，詢價意圖待確認。')
    return candidates,list(dict.fromkeys(alerts)),signals

def prompt(signals):
    rows=[]
    for code,values in signals.items():
        if not all(re.fullmatch(r'[a-zA-Z0-9.%#+_-]{1,28}',v) for v in values):continue
        rows.append(code+' '+LABELS[code]+' = '+' | '.join(values))
    if not rows:return ''
    return ('<|im_start|>system\nCompare technical values across sources in each row. '
        'Return ONLY the comma-separated row letters with different values, or NONE. '
        'Example: L = 12mm | 20mm and G = 24AWG | 24AWG -> L. /no_think<|im_end|>\n'
        '<|im_start|>user\n'+'\n'.join(rows)+'<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n')

def verify(answer,candidates):
    if answer=='NONE' and not candidates:return '模型未另指出差異，仍須人工確認。'
    if not re.fullmatch(r'[A-Z](?:\s*[,，]\s*[A-Z])*',answer):return '模型輸出未通過格式核對，僅列可回查的規則結果。'
    picked=set(re.split(r'\s*[,，]\s*',answer))
    safe=picked.intersection(candidates)
    note=('模型與規則均指出差異｜'+'、'.join(LABELS[k] for k in candidates if k in safe)+'。') if safe else ''
    if picked!=set(candidates):note+='模型與規則未完全一致，請逐項核對，未採用缺乏證據的判斷。'
    return note

def render(job,candidates,alerts,status):
    return '\n'.join(['6D 技術規格及風險核對 ｜ 待確認','對照同檔名前綴的 6A–6C 摘要。差異不代表規格錯誤或已結案。',status,'']+
        ['• '+s for s in list(candidates.values())+alerts] + ([] if candidates or alerts else ['目前可比欄位不足或未見明確差異，請核對原件。']))

