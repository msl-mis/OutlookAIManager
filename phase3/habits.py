"""Local descriptive statistics. Never save raw body lines."""
import re
from collections import Counter,defaultdict
from statistics import median
from matching_2d import classify,settings,extend
from phase2b.engine import config,Message
from matching_2d import scan
RULES=settings()
CFG=extend(config(),RULES)
QUOTED=re.compile(r'^\s*(?:>|[-_]{4,}|(?:from|sent|to|subject|寄件者|發件人|发件人|寄件人|收件者|寄件日期|主旨|原始郵件|轉寄郵件)\s*[:：]|on .{1,350} wrote:|.*(?:寫道|写道)[:：]|begin forwarded message|----------|--\s*$|sent from my|從我的.+傳送|此郵件及|disclaimer|confidentiality notice)',re.I)
OPEN=['Dear','Hi','Hello','Greetings','Good morning','Good afternoon','Good evening','各位好','各位主管','您好','你好','大家好','早安','午安','晚安']
CLOSE=['Best regards','Kind regards','Warm regards','Regards','Sincerely','Thanks and regards','Thanks & regards','Many thanks','Thank you','Thanks','Best wishes','敬祝','順頌','謝謝','感謝','谢谢','感恩','以上']
PHRASES=['請協助','麻煩','再請','煩請','敬請','請參考','請確認','請查收','請見附件','如附件','詳如附件','請提供','請回覆','請問','謝謝','感謝','辛苦了','Thank you for','Thanks for','Please find attached','Please see attached','Please kindly','Could you please','Would you please','Please confirm','Please advise','Please check','Kindly','We will','Let me know','For your reference','As discussed','As per','Sorry for']
def authored(text):
    lines=[]
    for line in text.splitlines():
        if QUOTED.search(line):break
        lines.append(line.strip())
    return '\n'.join(lines).strip()
def marker(lines,options):
    for line in lines:
        for opt in options:
            if re.match(r'^[\s,，!！]*'+re.escape(opt)+(r'\b' if opt.isascii() else ''),line,re.I):
                return opt
    return '未辨識'
def profile(sample):
    groups=defaultdict(list)
    targets=Counter()
    for row in sample['items']:
        text=authored(row['body'])
        if not text:continue
        lines=[s for s in text.splitlines() if s.strip()]
        zh=len(re.findall(r'[\u3400-\u9fff]',text))
        en=len(re.findall('[A-Za-z]+',text))
        lang='中文為主' if zh and zh>=en else '英文為主' if en else '其他'
        first=marker(lines[:1],OPEN)
        if first=='未辨識':
            first=next((x for x in ('您好','你好','好：','好,','好，') if x in lines[0][:22]),first)
        end=marker(reversed(lines[-7:]),CLOSE)
        phrases=[p for p in PHRASES if p.lower() in text.lower()]
        stats=(first,end,phrases,len(lines),len(text),bool(re.search(r'(?m)^(?:\d+[.)、]|[-•●])\s*',text)),bool(re.search(r'\n\s*\n',text)))
        keys={'全部',lang}
        dest=set(row['to'])
        domains={a.split('@')[-1] for a in dest}
        if len(domains)==1:keys.add('網域 '+next(iter(domains)))
        labels,_=classify(row['subject'],CFG,RULES)
        keys.update('類型 '+label for label in labels)
        if re.match(r'^\s*(FW|FWD|轉寄|轉發|转发)\s*[:：]',row['subject'],re.I):
            keys.add('主旨含轉寄前綴')
            for addr in dest:
                if addr.endswith('@'+row['own']) and row['own'] not in RULES['public_domains']:
                    for label in labels:targets[label,addr]+=1
        elif re.match(r'^\s*(RE|回覆|回复|答覆)\s*[:：]',row['subject'],re.I):
            keys.add('主旨含回覆前綴')
        for k in keys:groups[k].append(stats)
    def top(seq):
        return dict(Counter(seq).most_common(6))
    output={}
    for k,g in sorted(groups.items(),key=lambda p:(p[0]!='全部',-len(p[1]),p[0])):
        if k.startswith('網域 ') and len(g)<3:continue
        output[k]=dict(n=len(g),open=top(x[0] for x in g),close=top(x[1] for x in g),
                    phrases=top(w for x in g for w in x[2]),lines=median(x[3] for x in g),
                    chars=median(x[4] for x in g),lists=sum(x[5] for x in g),spacing=sum(x[6] for x in g))
    used=len(groups['全部'])
    return dict(at=sample['at'],checked=sample['checked'],used=used,skipped=sample['checked']-used,
                groups=output,forward=[[label,a,n] for (label,a),n in targets.most_common() if n>=2])
def incoming(row):
    subject=row['subject']
    kinds,_=classify(subject,CFG,RULES)
    codes,_=scan(Message(0,'','',subject,'',''),RULES)
    return dict(time=row['time'],subject=subject,sender=row['sender'] or row['address'] or '待確認',
                types='、'.join(kinds),parts='、'.join(codes) or '—',thread=row['thread'][:10])

