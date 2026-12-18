"""Local-only reader for one staged document. No Office automation or link resolution."""
import re,sys,json,logging,unicodedata,zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from phase6a.rfq import FIELDS,PRODUCTS,amounts,hit

from phase6c.scan import Scan,IMAGE_TYPES
LIMIT=20*1024*1024
class Review(Exception):pass

def clean(s):
    return ' '.join(unicodedata.normalize('NFKC',str(s)).split())

def xml(z,name):
    info=z.getinfo(name)
    if info.file_size>16*1024*1024:raise Review('XML 超過限制')
    b=z.read(info)
    if b'\0' in b or b'<!DOCTYPE' in b or b'<!ENTITY' in b:raise Review('XML 格式需人工檢查')
    return ET.fromstring(b)

def pdf(path,notes,scan):
    from pypdf import PdfReader
    with path.open('rb') as f:
        reader=PdfReader(f,strict=False)
        if reader.is_encrypted:raise Review('PDF 已加密')
        if len(reader.pages)>60:notes.add('僅解析前 60 頁')
        for i in range(min(len(reader.pages),60)):
            page=reader.pages[i]
            try:text=page.extract_text()
            except Exception:
                notes.add(f'第 {i+1} 頁文字層無法讀取')
                text=''
            sparse=len(text.strip())<24 or '\ufffd' in text
            if not scan and sparse:notes.add(f'第 {i+1} 頁無清晰文字，需 OCR 或人工查看')
            for line in text.splitlines():
                yield f'PDF 第 {i+1} 頁',line
            if scan:
                try:images=bool(len(page.images))
                except Exception:images=True
                if sparse or images:yield from scan.page(path,i)

def labels(cells):
    found={}
    for col,s in cells.items():
        s=clean(s)
        if re.fullmatch(r'(?:客戶)?(?:料號|品號|型號)|P/?N|part\s*(?:number|no\.?|#)|MPN',s,re.I):found[col]=('品號','')
        elif re.fullmatch(r'(?:qty|quantity|數量|用量)(?:\s*[(]?pcs[)]?)?',s,re.I):found[col]=('數量','')
        elif re.fullmatch(r'from|起點|起始腳位|端點A',s,re.I):found[col]=('FROM','')
        elif re.fullmatch(r'to|終點|終止腳位|端點B',s,re.I):found[col]=('TO','')
        elif re.fullmatch(r'年用量|EAU|annual (?:usage|demand)',s,re.I):found[col]=('年用量','')
        elif re.fullmatch(r'MOQ|最小訂購量',s,re.I):found[col]=('MOQ','')
        elif re.fullmatch(r'AWG|線規\s*\(AWG\)',s,re.I):found[col]=('','AWG')
        elif (m:=re.fullmatch(r'(?:length|線長|長度)\s*[/_(\[]?\s*(mm|cm|m)[)\]]?',s,re.I)):found[col]=('線長',m[1])
        elif re.fullmatch(r'供應商|品名|描述|description|material|材料|規格|specification|unit|單位|備註|remark[s]?|connector|接頭|線長|length|顏色|color',s,re.I):found[col]=('','')
    return found

def table(rows):
    header={}
    for loc,cells in rows:
        match=labels(cells)
        if len(match)>=2:
            header=match
            continue
        parts=[]
        endpoints={k:[val for col,val in cells.items() if header.get(col,('',))[0]==k] for k in ('FROM','TO')}
        paired=all(len(x)==1 for x in endpoints.values())
        if paired:parts.append('FROM '+endpoints['FROM'][0]+' -> '+endpoints['TO'][0])
        for col,val in cells.items():
            if paired and header.get(col,('',))[0] in ('FROM','TO'):continue
            prefix,suffix=header.get(col,('',''))
            if suffix and not re.fullmatch(r'\d+(?:\.\d+)?',val):suffix=''
            parts.append((prefix+' '+val+suffix).strip())
        yield loc,(' | ' if header else ' ').join(parts)

def excel(z,notes):
    wb=xml(z,'xl/workbook.xml')
    rels={x.get('Id'):x.get('Target','') for x in xml(z,'xl/_rels/workbook.xml.rels') if x.get('TargetMode')!='External'}
    shared=[]
    if 'xl/sharedStrings.xml' in z.namelist():
        shared=[''.join(t.text or '' for t in si.iterfind('.//{*}t')) for si in xml(z,'xl/sharedStrings.xml')]
    for i,sh in enumerate(wb.findall('.//{*}sheet')):
        if i>=20:notes.add('僅解析前 20 張工作表');break
        if sh.get('state','visible')!='visible':
            notes.add('略過隱藏工作表');continue
        rid=next((v for k,v in sh.attrib.items() if k.endswith('}id')),None)
        name=rels.get(rid,'').removeprefix('/').removeprefix('xl/')
        if not re.fullmatch(r'worksheets/[^/]+\.xml',name):
            notes.add('非一般工作表，未讀取');continue
        sheet=xml(z,'xl/'+name)
        title=clean(sh.get('name',''))[:40]
        hidden=set()
        for group in sheet.findall('.//{*}cols/{*}col'):
            if group.get('hidden') in ('1','true'):
                hidden.update(range(max(1,int(group.get('min'))),min(16384,int(group.get('max')))+1))
                notes.add('略過隱藏欄')
        def rows():
            for n,row in enumerate(sheet.findall('.//{*}sheetData/{*}row'),1):
                if n>3000:notes.add('工作表超過 3,000 列');break
                if row.get('hidden') in ('1','true'):notes.add('略過隱藏列');continue
                cells={}
                for c in row.findall('{*}c'):
                    if c.find('{*}f') is not None:
                        notes.add('公式未執行，公式欄位請核對');continue
                    col=re.match('[A-Z]+',c.get('r',''))
                    if not col:continue
                    if hidden:
                        number=0
                        for char in col[0]:number=26*number+ord(char)-64
                        if number in hidden:continue
                    typ=c.get('t','n')
                    val=c.findtext('{*}v','')
                    if typ=='s':val=shared[int(val)]
                    elif typ=='inlineStr':val=''.join(t.text or '' for t in c.iterfind('.//{*}t'))
                    elif typ in ('b','e'):continue
                    if clean(val):cells[col[0]]=clean(val)
                if cells:yield f'Excel「{title}」第 {row.get("r",n)} 列',cells
        yield from table(rows())

def word(z,notes):
    root=xml(z,'word/document.xml')
    if root.find('.//{*}drawing') is not None:notes.add('Word 圖形標線及圖文關聯請人工核對')
    if root.find('.//{*}del') is not None or root.find('.//{*}ins') is not None:
        notes.add('含修訂，請核對版本')
    def text(node):
        parts=[]
        for run in node.iterfind('.//{*}r'):
            if run.find('{*}rPr/{*}vanish') is not None or run.find('{*}rPr/{*}webHidden') is not None:
                notes.add('略過隱藏文字')
                continue
            for t in run:
                if t.tag.endswith('}t'):parts.append(t.text or '')
                elif t.tag.endswith(('}br','}tab')):parts.append(' ')
        return clean(''.join(parts))
    np=nt=0
    for child in root.find('{*}body'):
        if child.tag.endswith('}p'):
            np+=1
            yield f'Word 第 {np} 段',text(child)
        elif child.tag.endswith('}tbl'):
            nt+=1
            yield from table((f'Word 表 {nt} 第 {i} 列',{j:text(c) for j,c in enumerate(row.findall('{*}tc'))})
                             for i,row in enumerate(child.findall('{*}tr'),1))
        elif not child.tag.endswith('}sectPr'):notes.add('部分 Word 區塊需人工查看')

def blocks(path,notes,scan):
    if path.stat().st_size>LIMIT:raise Review('檔案超過 20 MiB')
    if path.suffix=='.dwg':
        cache=path.with_suffix('.cad')
        if not cache.is_file() or cache.stat().st_size>4*1024*1024:raise Review('DWG 未能安全解碼，請核對原圖')
        data=json.loads(cache.read_text('utf8'))
        notes.add('DWG 文字、屬性及原始量測僅供核對。未核實尺寸標線、外部參照、接腳、圖層狀態與組裝關係')
        if data.get('partial'):notes.add('部分標註或圖塊未展開，請核對原圖')
        for row in data['rows']:
            if not re.fullmatch('[A-F0-9]{1,16}',row['h']) or row['k'] not in ('文字','屬性','標註','圖塊','量測'):continue
            for text in row['v'].splitlines():
                if '%<' in text or '%%' in text or '<>' in text:continue
                yield 'DWG '+row['k']+' #'+row['h'],text
        return
    if scan and path.suffix in IMAGE_TYPES:
        yield from scan.images(path)
        return
    if path.suffix=='.pdf':
        yield from pdf(path,notes,scan)
        return
    if path.suffix not in ('.xlsx','.docx'):raise Review('不支援的格式')
    if not zipfile.is_zipfile(path):raise Review('可能加密、損毀或格式不符')
    with zipfile.ZipFile(path) as z:
        if len(z.infolist())>2500 or sum(i.file_size for i in z.infolist())>80*1024*1024:
            raise Review('解壓大小或項目數超限')
        if any(i.flag_bits&1 for i in z.infolist()):raise Review('已加密')
        if any('vbaproject' in n.lower() for n in z.namelist()):raise Review('包含巨集，略過')
        if any('/media/' in n or '/embeddings/' in n for n in z.namelist()):notes.add('內嵌圖片或物件需人工核對')
        yield from (excel if path.suffix=='.xlsx' else word)(z,notes)
        if scan and any('/media/' in n for n in z.namelist()):
            try:
                from phase6c.office import pictures
                yield from pictures(z,xml,scan,notes)
            except Exception:notes.add('Office 內嵌圖片未完整辨識')

EXTRA={
 '版本':r'\bREV(?:ISION)?[.: ]+[a-z0-9._-]{1,12}|版本[: ]*[A-Z0-9.-]{1,12}',
 '圖號':r'(?:圖號|drawing\s*(?:no\.?|number|#)|dwg\.?\s*(?:no\.?|#)?)[: ]*[A-Z0-9][A-Z0-9._/-]{2,40}',
 '屏蔽':r'編織|鋁箔|屏蔽|shield(?:ed|ing)?|braid(?:ed)?',
 '端子或接頭':r'\b(?:JST|Molex|Hirose|Amphenol|TE Connectivity)\b(?:\s+[a-z0-9-]*\d[a-z0-9-]*)?'}
def parse(path,ocr=False):
    notes=set()
    with Scan(notes) as worker:
        result=collect(path,notes,worker if ocr else None)
        result.update(ocrPages=worker.used,ocrRead=worker.recognized)
        return result

def collect(path,notes,scan):
    from phase6h.review import extract,render
    deep=[]
    deep_partial=False
    output=[]
    evidence=[]
    def record(key,val,loc):
        if len(evidence)<480:evidence.append(dict(key=key,value=val[:80],loc=loc))
        else:notes.add('交叉核對欄位超出上限')
    seen=set()
    total=0
    for ordinal,(loc,line) in enumerate(blocks(path,notes,scan),1):
        line=clean(line)
        total+=len(line)
        if total>180000 or len(output)>=120:notes.add('摘要達上限，後續內容未解析');break
        if len(line)>2000:notes.add('超長行僅取開頭');line=line[:2000]
        if not line:continue
        if hit(r'不需要|不使用|取消|不含|改為|without|do not|not required|obsolete|superseded',line):
            notes.add('含否定或變更敘述，該行未採用');continue
        isocr=loc.startswith('6C OCR')
        if isocr and (hit(r'\+\s*/\s*[^-]|[\dA-Z]\s*一\s*[A-Z\d]',line) or
                      len(re.findall(FIELDS['線長候選'],line,re.I))>1):
            notes.add('疑似料號分隔符、公差或多組尺寸，請勿將公差當作另一線長')
            value=loc+'　符號或尺寸待確認「'+line[:140]+'」'
            if value not in seen:output.append(value);seen.add(value)
            continue
        if len(deep)<160:
            try:deep.extend(extract(loc,line,ordinal))
            except (ValueError,ArithmeticError):deep_partial=True
        else:deep_partial=True
        if loc.startswith(('DWG 圖塊','DWG 量測')):continue
        facts=[]
        if loc.startswith('DWG '):
            from phase6i.brief import features
            for label,v in features(line):
                record(label,v,loc)
                facts.append(label+' '+v)
            for label,pat in [('接腳文字',r'\b(?:PIN|P)\s*#?\d{1,3}\b|接腳\s*\d{1,3}'),
                              ('加工註記',r'剝線|焊接|壓接|拉力|耐壓|導通|絕緣|成型|\b(?:crimp|solder|strip length|overmold|hipot)\b'),
                              ('公差文字',r'(?:±|\+/-)\s*\d+(?:\.\d+)?\s*(?:mm|cm|%)?')]:
                for m in re.finditer(pat,line,re.I):
                    record(label,m[0],loc)
                    facts.append(label+' '+m[0])
        for name,pattern in PRODUCTS.items():
            if hit(pattern,line):
                facts.append(name)
                record('產品線索',name,loc)
        for k,p in (FIELDS|EXTRA).items():
            for m in re.finditer(p,line,re.I):
                if k in ('HDMI 版本','DP 版本','LAN 等級','USB 版本') and hit(r'不是|並非|不支援|不適用|舊版|不採用|\b(?:not|obsolete|ignore|except|replace)\b',line):continue
                if k=='品號' and not hit(r'\d',m[0]):continue
                if k=='線長候選' and hit(r'(?:外徑|厚度|OD|pitch|diameter|Ø)\s*[:=]?\s*$',line[:m.start()]):continue
                label='尺寸候選' if k=='線長候選' and (not hit(r'線長|長度|length',line) or hit(r'剝線|剝皮|strip(?:ping)? length|crimp height|壓接高度',line)) else k
                record(label,m[0],loc)
                facts.append(m[0][:80] if m[0].startswith(label) else label+' '+m[0][:80])
        for k,v in amounts(line):
            if k=='詢價數量':k='表列數量（用途待確認）'
            record(k,v,loc)
            facts.append(k+' '+v[:80])
        if isocr and hit(r'pin\s*[\d#]|接腳|線序|腳位|剝線|剥线|公差|tolerance|strip length|[±]|\+/-|(?:線長|長度|length|線規|品號|圖號|尺寸|端子|料號|剥线|线长|图号|线规|加工|焊接|拉力|耐壓|扭力|接線|接线|wire size|part no|drawing no)',line):
            facts.append('原圖文字候選「'+line[:110]+'」')
        if len(facts)>14:notes.add('單行僅列前 14 項')
        if facts:
            value=loc+'　'+'、'.join(dict.fromkeys(facts[:14]))
            if value not in seen:output.append(value);seen.add(value)
    if not output and not deep:notes.add('未辨識到明確規格，請核對原件')
    if deep_partial:notes.add('深度判讀僅列部分項目')
    result=dict(lines=output,notes=sorted(notes),evidence=evidence)
    result.update(deepRows=deep,deepBrief=render(deep,deep_partial or bool(notes)))
    if path.suffix=='.dwg':
        from phase6g.brief import summarize
        result['cadBrief']=summarize(evidence)
        result['shapes']=json.loads(path.with_suffix('.cad').read_text('utf8')).get('shapes',{})
    return result

if __name__=='__main__':
    logging.disable(logging.CRITICAL)
    path=Path(sys.argv[1])
    try:result=parse(path,ocr="--ocr" in sys.argv)
    except Review as e:result=dict(lines=[],notes=[str(e)])
    except Exception:result=dict(lines=[],notes=['檔案無法完整解析'])
    path.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=True),encoding='ascii')

