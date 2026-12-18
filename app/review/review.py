"""Engineering-only evidence. Never infer connectivity from graphical proximity."""
import json,re,sys
from decimal import Decimal
from collections import defaultdict
R=re.I
NUM=r'\d{1,6}(?:\.\d{1,5})?'
UNIT=r'(?:mm|cm|m|毫米|公分|公尺)'
PN=re.compile(r'(?<![a-z0-9])(?:p/?n|mpn|part[\s_]*(?:no\.?|number|#)|品號|料號|型號)\s*[:=#]?\s*([a-z0-9][a-z0-9._/-]{1,45})(?![\w./-])',R)
QTY=re.compile(r'(?<![a-z])(?:qty|quantity|用量|數量)\s*[:=]?\s*('+NUM+r')\s*(pcs?|ea|sets?|個|件|組|條|'+UNIT+r')?(?![\d.,/%a-z])',R)
END=r'((?:CN|J|P|X|CON|端)[0-9A-Z]{1,4})\s*[-.:/ ]\s*(?:PIN\s*#?\s*)?(\d{1,3})(?!\w)'
PAIR=re.compile(r'(?<!\w)'+END+r'\s*(?:→|->|=>|至|到|\bto\b|↔|<->)\s*'+END,R)
DIM=re.compile(r'(?<![a-z])(?P<role>成品線長|線長|全長|總長|(?:cable |overall )?length|剝線長度|剝皮長度|strip(?:ping)? length|壓接高度|crimp height|外徑|O\.?D\.?|間距|pitch)\s*[:=]?\s*(?P<n>'+NUM+r')\s*(?P<u>'+UNIT+r')?(?:\s*(?:±|\+/-)\s*(?P<t>'+NUM+r')\s*(?P<tu>'+UNIT+r'|%)?)?(?![a-z\d.])',R)
PROCESS={'剝線':r'剝線|剝皮|\bstrip(?:ping)?\b','焊接':r'焊接|焊錫|\bsolder(?:ing)?\b','壓接':r'壓接|\bcrimp(?:ing)?\b','成型':r'成型|overmold','耐壓':r'耐壓|hipot','導通':r'導通|continuity','絕緣':r'絕緣測試|insulation resistance','拉力':r'拉力|pull (?:test|force)'}
LABEL={'bom':'BOM 用量候選','wire':'接線候選','color':'線色候選','dim':'尺寸與公差','process':'加工／測試','native':'CAD 原始量測'}
def source(loc,n):
    if loc.startswith('DWG '):return loc
    m=re.search(r'PDF 第 \d+ 頁|第 \d+ 列|Word 表 \d+ 第 \d+ 列|Word 第 \d+ 段',loc)
    return ('OCR ' if 'OCR' in loc else '')+(m[0] if m else '圖片')+f'／摘錄{n}'
def scale(unit):
    return Decimal({'mm':1,'毫米':1,'cm':10,'公分':10,'m':1000,'公尺':1000}[unit.lower()])
def fmt(v):return format(v.normalize(),'f')
def extract(loc,line,n):
    if len(line)>500 or re.search(r'不需|勿|不得|禁止|不含|不使用|取消|改為|舊版|僅供|取代|不用|無需|不適用|未定|變更|\b(?:not|no longer|obsolete|ignore|without|dnp|tbd|superseded|instead|except)\b',line,R):return []
    out=[]
    def add(kind,key,v):
        out.append(dict(k=kind,key=key,v=v,loc=source(loc,n),ocr='OCR' in loc))
    if loc.startswith('DWG 量測') and re.fullmatch(r'\d{1,9}(?:\.\d{1,6})?',line):
        add('native','圖面單位',line)
        return out
    parts=PN.findall(line);qty=QTY.findall(line)
    if len(qty)==1:
        tail=line[QTY.search(line).end():].strip()
        if tail and not tail.startswith(('|',',',';', '、','，','。')):qty=[]
    if len(parts)==len(qty)==1 and any(c.isdigit() for c in parts[0]) and not re.search(r'年用量|月用量|詢價|採購|MOQ|annual|order qty|price|每批|報價|樣品|sample|[~～]|\d\s*[-/]\s*\d+\s*(?:pcs|ea)',line,R):
        x,u=qty[0]
        if Decimal(x)>0:add('bom',parts[0].upper(),fmt(Decimal(x))+' '+(u.lower() or '單位待確認'))
    pairs=PAIR.findall(line)
    for a,p,b,q in pairs:
        left,right=a.upper()+'.'+p,b.upper()+'.'+q
        add('wire',left,right)
        colors=re.findall(r'\b(?:RED|BLACK|WHITE|BLUE|GREEN|BROWN|YELLOW|ORANGE|GRAY|GREY|VIOLET|PINK)\b|[紅黑白藍綠棕黃橙灰紫粉]色',line,R)
        if len(pairs)==1 and len(colors)==1:add('color',left+' → '+right,colors[0].upper())
    # Keep upper and lower bounds distinct; never split an asymmetric tolerance into two lengths.
    for m in DIM.finditer(line):
        role=m['role'].lower()
        if re.search('strip|剝',role):role='剝線長度'
        elif re.search('crimp|壓接',role):role='壓接高度'
        elif re.search('length|線長|全長|總長',role):role='線長' if role!='length' else '長度（部位待確認）'
        elif role in ('pitch','間距'):role='間距'
        else:role='外徑'
        unit=m['u'] or m['tu']
        tail=line[m.end():].lstrip()
        asym=re.match(r'\+\s*('+NUM+r')\s*('+UNIT+r')?\s*/\s*-\s*('+NUM+r')\s*('+UNIT+r')?(?![\da-z.%])',tail,R)
        if asym and not m['t']:unit=unit or asym[4] or asym[2]
        elif tail.startswith(('+','-','±','~','～','/','–','至')):continue
        if not unit or unit=='%':continue
        x=Decimal(m['n'])*scale(unit)
        value=fmt(x)+' mm'
        if asym:
            hi=Decimal(asym[1])*scale(asym[2] or asym[4] or unit)
            lo=Decimal(asym[3])*scale(asym[4] or asym[2] or unit)
            if lo>x:continue
            value+=' +'+fmt(hi)+'/-'+fmt(lo)+' mm（'+fmt(x-lo)+' 至 '+fmt(x+hi)+' mm）'
        elif m['t']:
            tol=Decimal(m['t'])*(x/100 if m['tu']=='%' else scale(m['tu'] or unit))
            if tol>x:continue
            value+=' ± '+fmt(tol)+' mm（'+fmt(x-tol)+' 至 '+fmt(x+tol)+' mm）'
        else:value+='（公差待確認）'
        add('dim',role,value)
    ops=[k for k,p in PROCESS.items() if re.search(p,line,R)]
    for op in ops:
        param=''
        if len(ops)==1 and op in ('拉力','耐壓','絕緣','導通'):
            vals=re.findall(r'(?<![.\d])(?:>=|<=|≥|≤|>|<)?\s*'+NUM+r'\s*(?:VDC|VAC|kV|mA|kgf|MΩ|mΩ|N|V|秒|sec|s)(?![a-z])',line,R)
            if vals:param='、'.join(x.strip() for x in vals[:3])+'（條件待核）'
        add('process',op,param or '請核對工法及驗收條件')
    return out[:15]

def render(rows,partial=False):
    if not rows:return ''
    grouped=defaultdict(dict)
    for r in rows:
        at=('附'+str(int(r['index']))+' ' if 'index' in r else '')+r['loc']
        grouped[(r['k'],r['key'])].setdefault(r['v'],at)
    lines=['工程圖面交叉核對（待確認）']
    if any(r['ocr'] for r in rows):lines.append('含 OCR 文字，須逐項回查原圖。')
    warnings=[];sections=defaultdict(list)
    targets=defaultdict(dict)
    for (kind,key),data in grouped.items():
        if kind=='wire':
            for target,loc in data.items():targets[target][key]=loc
    for target,sources in targets.items():
        if len(sources)>1:
            warnings.append(target+' 有多個來源，請核對共接或線序。'+'；'.join(k+'〔'+v+'〕' for k,v in list(sources.items())[:2]))
    for (kind,key),data in grouped.items():
        vals=list(data.items())
        if len(vals)>1 and kind!='native':
            why={'wire':'請確認分接或不同線序','color':'請確認兩端線色','bom':'請核對版次、部位及單套用量','dim':'請核對尺寸起訖、版次及公差','process':'請核對適用條件'}[kind]
            warnings.append(key+' 有多種標示，'+why+'。'+'；'.join(v+'〔'+at+'〕' for v,at in vals[:2]))
        for v,at in vals:
            sections[kind].append(key+(' → ' if kind=='wire' else '　')+v+'〔'+at+'〕')
    if warnings:lines.extend(['優先釐清']+warnings[:4])
    for k in LABEL:
        if k not in sections:continue
        items=sections[k]
        lines.append(LABEL[k]+{'bom':'（非採購量）','native':'（未換算比例，不作為成品尺寸）'}.get(k,''))
        lines.extend('・'+v for v in items[:4])
        if len(items)>4:partial=True
    if 'wire' not in sections:lines.append('未讀到明確的兩端接線對照，請核對線序表。')
    if 'bom' not in sections:lines.append('未能配對料號與用量，請核對 BOM。')
    out=[]
    for l in lines:
        if sum(map(len,out))+len(l)>2050:partial=True;break
        out.append(l)
    if partial or len(warnings)>4:out.append('僅列部分線索，其他項目請核對原圖。')
    return '\n'.join(out)

if __name__=='__main__':
    data=json.load(sys.stdin)
    print(json.dumps(dict(brief=render(data['rows'],data['partial'])),ensure_ascii=True))