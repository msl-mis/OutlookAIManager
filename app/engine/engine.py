"""Pure local rules. No mailbox access or message persistence."""
from dataclasses import dataclass
from pathlib import Path
from collections import defaultdict
from itertools import chain
import json, re, unicodedata

def config():
    return json.loads(Path(__file__).with_name('rules.json').read_text(encoding='utf-8-sig'))

def norm(value):
    return unicodedata.normalize('NFKC', value or '').upper().strip()

def usable(value):
    return '' if norm(value) in ('', '待確認', 'N/A', 'UNKNOWN') else value.strip()

def literal(value):
    text=norm(value)
    if not text:
        raise ValueError('空白規則')
    pattern=re.escape(text)
    if re.match('[A-Z0-9]',text):
        pattern='(?<![A-Z0-9])'+pattern
    if re.match('[A-Z0-9]',text[-1]):
        pattern+='(?![A-Z0-9])'
    return pattern

@dataclass(frozen=True)
class Message:
    row:int
    sender:str
    address:str
    subject:str
    folder:str
    conversation:str
    files:tuple=()
    store:str=''
    received:str=''

    @classmethod
    def from_inventory(cls,row,values):
        _,sender,email,subject,folder,cid,_,names=values
        return cls(row,sender,email,subject,folder,cid,tuple((names or '').splitlines()),received=str(values[0] or ''))

def types(text,rules):
    # Longer phrases take precedence only where the matched text overlaps.
    terms=defaultdict(set)
    for label,words in rules['types'].items():
        for word in words:
            terms[norm(word)].add(label)
    pattern='|'.join(literal(w) for w in sorted(terms,key=len,reverse=True))
    hits=defaultdict(list)
    for match in re.finditer(pattern,norm(text)):
        for label in sorted(terms[match[0]]):
            hits[label].append(match[0])
    return dict(hits) or {'Others／其他':[]}

def evidence(msg,rules):
    address=norm(msg.address)
    domain=address.split('@')[-1] if re.fullmatch(r'[^@\s]+@[^@\s]+',address) else ''
    internal=bool(domain and domain in set(map(norm,rules['internal_domains'])))
    fields={'寄件者名稱':norm(msg.sender),'主旨':norm(msg.subject)}
    fields.update({f'附件名{i}':norm(f) for i,f in enumerate(msg.files,1)})
    customers=defaultdict(list)
    verified=set()
    for name,info in rules['customers'].items():
        if not internal and domain:
            for key,val,source in [('verified_domains',domain,'已核對網域'),('verified_addresses',address,'已核對地址')]:
                if val in set(map(norm,info[key])):
                    verified.add(name)
                    customers[name].append(source)
        for alias in [name,*info['aliases']]:
            for field,text in fields.items():
                if re.search(literal(alias),text):
                    customers[name].append(field+' '+alias)
    patterns=list(rules['part_formats'])
    if len(customers)==1:
        info=rules['customers'][next(iter(customers))]
        patterns.extend(re.escape(norm(v)) for v in info['verified_parts'] if norm(v))
    parts=defaultdict(list)
    unresolved=set()
    for field,text in fields.items():
        if field=='寄件者名稱':
            continue
        for pattern in patterns:
            for hit in re.finditer(r'(?<![A-Z0-9-])(?:'+pattern+r')(?![A-Z0-9-])',text):
                if hit[0].endswith('-XXXX'):
                    unresolved.add(hit[0])
                elif hit[0]:
                    parts[hit[0]].append(field)
        for hit in re.findall(r'(?<![A-Z0-9-])CAS-[A-Z0-9]+(?:-[A-Z0-9]+)*',text):
            if hit not in parts:
                unresolved.add(hit)
    reasons=[]
    if len(customers)!=1:
        reasons.append('客戶線索衝突' if customers else '缺少客戶')
    if not verified:
        reasons.append('客戶僅有文字線索或尚未核對寄件來源')
    if len(parts)!=1:
        reasons.append('同封多品號' if parts else '缺少明確品號')
    elif '主旨' not in next(iter(parts.values())):
        reasons.append('品號僅在附件名稱出現')
    if unresolved:
        reasons.append('其他 CAS 編號格式或占位符待核對')
    cid=usable(msg.conversation or '')
    scope=usable(msg.store or '') or usable(msg.folder or '')
    if not cid or not scope:
        reasons.append('缺少對話識別碼或資料來源')
    return dict(row=msg.row,version=rules['version'],customers=dict(customers),parts=dict(parts),
                other_codes=sorted(unresolved),thread=(scope,cid) if scope and cid else None,
                types=types(msg.subject,rules),reasons=reasons,progress='待確認',
                reply='待確認',engineering='待確認',association='待確認',key=None,related_rows=[])

def review(messages,rules=None):
    """Return evidence per source row. Never infer progress or merge records."""
    if rules is None:
        rules=config()
    messages=list(messages)
    rows=[evidence(m,rules) for m in messages]
    seen=set()
    for msg,r in zip(messages,rows):
        fingerprint=(r['thread'],msg.received,norm(msg.address),norm(msg.subject),tuple(msg.files))
        if fingerprint in seen:
            r['reasons'].append('重複資料，無法作為第二封佐證')
        seen.add(fingerprint)
    if len({r['row'] for r in rows})!=len(rows):
        raise ValueError('來源列號重複')
    threads=defaultdict(list)
    pairs=defaultdict(list)
    for r in rows:
        if r['thread']:
            threads[r['thread']].append(r)
        if len(r['customers'])==len(r['parts'])==1:
            pair=(next(iter(r['customers'])),next(iter(r['parts'])))
            pairs[pair].append(r)
    for group in threads.values():
        mixed=any(len(set(chain.from_iterable(x[field] for x in group)))>1
                  for field in ('customers','parts'))
        for r in group:
            if mixed or any(x['other_codes'] for x in group):
                r['reasons'].append('同一對話有衝突或未辨識編號')
    for pair,group in pairs.items():
        for r in group:
            if not r['thread']:
                continue
            r['related_rows']=[x['row'] for x in group if x['thread'] and x['thread']!=r['thread']]
            if r['related_rows']:
                r['reasons'].append('同客戶同品號跨對話，分開核對')
            if not r['reasons']:
                r['key']=(*pair,*r['thread'])
                r['association']='分組候選'
    candidates=defaultdict(list)
    for r in rows:
        if r['key']:
            candidates[r['key']].append(r)
    for group in candidates.values():
        if len(group)<2:
            group[0].update(key=None,association='待確認')
            group[0]['reasons'].append('缺少第二封獨立佐證')
        for r in group:
            r['support_rows']=[x['row'] for x in group if x is not r]
    for r in rows:
        r.setdefault('support_rows',[])
    return rows

