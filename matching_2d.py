"""2D supplemental signals. Candidates never grant trusted identity or case status."""
from phase2b.engine import norm,literal,types
from collections import defaultdict
from pathlib import Path
from copy import deepcopy
import re,json

def settings():
    return json.loads(Path(__file__).with_name('rules_2d.json').read_text(encoding='utf-8-sig'))

def extend(base,rules):
    out=deepcopy(base)
    out['version']=rules['version']
    for k,words in rules['additions'].items():
        out['types'][k]=list(dict.fromkeys([*out['types'][k],*words]))
    for name,values in rules['mappings'].items():
        if not name.strip():raise ValueError('空白客戶名稱')
        customer=out['customers'].setdefault(name,dict(aliases=[],verified_domains=[],verified_addresses=[],verified_parts=[]))
        for key in customer:
            for val in values.get(key,[]):
                if not val.strip():raise ValueError('空白設定')
                if key=='verified_domains' and val.lower() in rules['public_domains']:
                    raise ValueError('共用網域只能核對個別信箱')
                customer[key].append(val.strip())
    return out

def classify(text,cfg,rules):
    # Word boundaries on English acronyms, including filenames and PO + numeric references.
    value=norm(text)
    value=re.sub(r'(?<![A-Z0-9])(RFQ|PO)(?=[0-9]{4,}(?![A-Z0-9]))',r'\1 ',value)
    out=types(value,cfg)
    if 'Others／其他' in out:
        return out,[w for w in rules['review_only'] if re.search(literal(w),value)]
    return out,[]

def map_domains(domains,own,folders,results,cfg,rules):
    mapping={}
    for d,nums in domains.items():
        tokens=set(norm(d).split('.'))-set('MAIL EMAIL CLOUD SMTP MICROSOFT ONMICROSOFT OUTLOOK EXCHANGE OFFICE GROUP GOOGLE CORPORATE COMPANY GLOBAL INFO ASIA TECH'.split())
        tokens={t for t in tokens if len(t)>=4 and re.fullmatch('[A-Z0-9-]+',t)}
        verified={n for n,v in cfg['customers'].items() if d in [s.lower() for s in v['verified_domains']]}
        found=defaultdict(set)
        linked={}
        block=d in own or d in rules['public_domains'] or d=='待確認'
        if not block:
            for i,(_,lev,name,_) in enumerate(folders,6):
                text=norm(name)
                if lev and '@' not in text and any(re.search(literal(t),text) for t in tokens):
                    linked[i]=name
            for n,v in cfg['customers'].items():
                for alias in [n,*v['aliases']]:
                    if norm(alias) in tokens:found[n].add('網域片段同名')
                    if any(re.search(literal(alias),norm(t)) for t in linked.values()):found[n].add('同字資料夾含客戶名稱')
        mentions=defaultdict(list)
        for i in nums:
            for n in results[i-6]['customers']:mentions[n].append(i)
        state=('與帳戶同網域' if d in own else '共用網域' if d in rules['public_domains'] else
               '已核對' if len(verified)==1 and not block and set(found)<=verified else
               '線索衝突' if len(verified|set(found)|set(mentions))>1 else '待確認')
        mapping[d]=(state,verified,dict(found),linked,dict(mentions))
    return mapping

def scan(msg,rules):
    """Do not truncate revision suffixes. Keep unlabeled IDs separate from approved parts."""
    labels={norm(w):role for key,role in [('company_labels','公司'),('customer_labels','客戶'),('generic_labels','歸屬待確認'),('excluded_labels','非品號標籤')] for w in rules[key]}
    prefix='|'.join(re.escape(w) for w in sorted(labels,key=len,reverse=True))
    # Collect direct labels, including PN:nnn and 客戶料號 ABC-123.
    marker=re.compile(r'(?<![A-Z0-9])('+prefix+r')\s*\.?\s*(?:NO\.?)?\s*[:：#=、_\-]?\s*([A-Z0-9][A-Z0-9_.\-/]{2,47})(?![A-Z0-9_-])')
    cas=re.compile(r'(?<![A-Z0-9-])(?:'+rules['cas_candidate']+r')(?![A-Z0-9-])')
    hits=defaultdict(set)
    excluded=defaultdict(set)
    for field,raw in [('主旨',msg.subject),*((f'附件名{i}',Path(n).stem) for i,n in enumerate(msg.files,1))]:
        if field!='主旨' and re.match(r'^(IMAGE|LOGO|IMG|OUTLOOK[-_])[\w .()-]*$',norm(raw)):continue
        text=norm(raw).translate(str.maketrans('‐‑–—−','-----'))
        covered=set()
        for match in marker.finditer(text):
            label,code=match.groups()
            code=code.rstrip('._-/')
            if not re.search('[0-9]',code) or len(code)<4 or re.fullmatch(r'(?:19|20)\d\d(?:[-/.]\d{1,2}){0,2}',code):continue
            if code.startswith('CAS-') and (not cas.fullmatch(code) or 'XXXX' in code):continue
            role=labels[label]
            covered.add(match.start(2))
            if role=='非品號標籤':
                excluded[code].add(field+' '+label)
            else:
                hits[code].add((role,field,label))
        for hit in cas.finditer(text):
            if hit.start() in covered or 'XXXX' in hit[0]:continue
            if not re.search('[0-9]',hit[0][4:]):continue
            hits[hit[0]].add(('歸屬待確認',field,'CAS 格式'))
    for v in set(hits)&set(excluded):
        hits[v].add(('標籤衝突','跨欄位','其他單據'))
    return dict(hits),dict(excluded)

def ownership(items):
    tags={v[0] for v in items}-{'歸屬待確認'}
    if not tags:return '歸屬待確認'
    if len(tags)>1 or '標籤衝突' in tags:return '標籤衝突'
    return next(iter(tags))+'標籤'

