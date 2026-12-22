"""Taipei day-end evidence report. No Outlook, network, or message text."""
from pathlib import Path
import sys,json,sqlite3,hashlib,re,statistics
from collections import Counter,defaultdict
from contextlib import closing
from datetime import datetime,date,timedelta,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from coverage.compare import compare
from core.daily import save
TZ=timezone(timedelta(hours=8))
DAY=timedelta(days=1)
def uid(token):
    return hashlib.sha256(('op|'+token).encode()).hexdigest().upper()
def title(op):
    return {'reply':'B 收悉／回覆','final':'E 正式回覆'}.get(op['kind'],'C 內部追問' if op.get('trigger7d') else 'C 內部轉發')
def team(op):
    return op.get('team') if op.get('team') in ('工程','生管','品保') else '部門待確認'
def calendar(root):
    raw=json.loads((root/'reminders/calendar.json').read_text('utf-8-sig'))
    days={}
    for k in ('holidays','workingDays'):
        if not isinstance(raw[k],list):raise ValueError('calendar')
        for s in raw[k]:
            d=date.fromisoformat(s)
            if d in days:raise ValueError('calendar')
            days[d]=k=='workingDays'
    return days
def due(stamp,days):
    t=datetime.fromisoformat(stamp)
    for i in range(1,371):
        d=t+i*DAY
        if days.get(d.date(),d.weekday()<5):return d.isoformat()
    raise ValueError('calendar')
def load_cases(c,data):
    if c.execute('select store from account').fetchone()!=(data['store'],):raise ValueError('mailbox')
    records={k.upper():r for k,r in data['records'].items()}
    cases={}
    parents=defaultdict(list);threads=defaultdict(list)
    for par,thread,sender,received in c.execute('SELECT reply_to,conversation,sender,received FROM inbox WHERE received IS NOT NULL'):
        if par:parents[par].append(received)
        elif thread and sender:threads[thread].append((received,sender))
    counts=dict(c.execute('SELECT mid,count(*) FROM outgoing WHERE mid IS NOT NULL GROUP BY mid'))
    for cid,src,opened,raw in c.execute('SELECT id,source,opened,detail FROM cases LEFT JOIN needs7c USING(source)'):
        r=records.get(src,{})
        actions={uid(op['token']):op for op in r.get('actions',[]) if op.get('token')}
        label=re.sub(r'[^0-9A-Za-z一-鿿 ._-]','',r.get('label7f') or '')[:36].strip()
        contact=next((o['contact'][:10] for o in actions.values() if o.get('contact')),None)
        identity=label or ('來源 '+contact if contact else '來源待確認')
        cases[cid]=dict(source=src,label=identity+' · '+cid[:10],opened=opened,ops=actions,uncertain={},rows=[],branches=defaultdict(list),
            needs=json.loads(raw) if raw else None,moved=bool(r.get('movedAt')),deleted=bool(r.get('deletedAt')))
    for row in c.execute('SELECT case_id,id,role,stage,created,sent,mid FROM outgoing ORDER BY created,id'):
        obj=cases[row[0]]
        obj['rows'].append(row[1:])
        _,oid,role,stage,created,sent,mid=row
        if role=='C' and sent and mid:
            meta=obj['ops'].get(oid,{}).get('sentEvidence') or {}
            possible=list(parents[mid])
            if counts[mid]>1:possible.append(sent)
            possible.extend(t for t,s in threads[meta.get('conversation')] if t>=sent and s in (meta.get('people') or []))
            if possible:obj['uncertain'][oid]=min(possible)
    for row in c.execute('SELECT * FROM progress7b ORDER BY received'):
        cases[row[0]]['branches'][row[1]].append(row)
    resolved=dict(c.execute('SELECT earlier,received FROM resolved7d JOIN inbox ON later=source'))
    return cases,resolved
def stats(counter):
    return '、'.join(f'{k} {v} 次' for k,v in counter.most_common()) or '無足夠紀錄'
def daily(day,cases,resolved,days,metrics=None):
    begin=day.isoformat();end=(day+DAY).isoformat()
    cnt=Counter();todo=[];details=[];changes=Counter();rates=[];departments=defaultdict(Counter)
    unresolved=Counter()
    for cid,case in cases.items():
        label=case['label'];events=[];work=[];branches=[]
        exists=case['opened'] and case['opened']<end
        if exists and case['opened']>=begin:cnt['新收原信']+=1
        esent=any(role=='E' and sent and sent<end for _,role,_,_,sent,_ in case['rows'])
        for oid,role,stage,created,sent,mid in case['rows']:
            op=case['ops'].get(oid)
            if not op or not created or created>=end:continue
            exists=True
            name=title(op)
            if role=='C':name+=' '+team(op)
            if created>=begin:events.append(created[11:16]+' '+name+' 建稿紀錄')
            if not sent or sent>=end:
                if not esent or role!='B':
                    work.append(name+' 尚無寄出證據')
                continue
            if sent>=begin:
                cnt[role]+=1
                comp=op.get('comparison') or {}
                if comp.get('status')=='已比對' and isinstance(comp.get('rate'),(int,float)):
                    rates.append(comp['rate'])
                    tags=comp.get('tags',[])
                    changes.update(tags)
                    info=f"差異 {comp['rate']:.1f}%（增 {comp['added']} 字、減 {comp['removed']} 字）"
                    if tags:info+='　'+'、'.join(tags)
                else:info='差異待確認'
                events.append(sent[11:16]+' '+name+' 已寄　'+info)
            if role!='C':continue
            replies=[r for r in case['branches'][oid] if r[5] and r[6] and r[6]<end]
            for r in replies:
                if r[6]>=begin:
                    cnt['D']+=1
                    events.append(r[6][11:16]+' D '+team(op)+' 回信已配對')
            branches.extend(r for r in replies if not resolved.get(r[5]) or resolved[r[5]]>=end)
            if not replies:
                sent_topics=next((r[4] for r in case['branches'][oid]),None)
                branches.append((cid,oid,team(op),'sent',sent_topics,None,None,None))
            if not mid or not (op.get('sentEvidence') or {}).get('internalTo') or (not replies and case['uncertain'].get(oid,'9999')<end):
                if not replies and not esent:work.append(name+' 關聯待確認')
                continue
            limit=due(sent,days)
            if replies:
                if replies[0][6]>=begin:departments[team(op)]['配對首封回信']+=1
            elif not esent:
                if limit<end:
                    departments[team(op)]['到期未配對']+=1
                    work.append(name+' 到期未配對（'+limit[5:16].replace('T',' ')+'）')
                else:work.append(name+' 回信計時中')
            if begin<=(op.get('notified7e') or '')<end:cnt['提醒']+=1
        if not exists:continue
        if events:details+=['  '+label]+['    '+v for v in sorted(events)]
        if esent:
            cnt['E已寄']+=1
            continue
        if case['needs'] and branches:
            review=compare(case['needs'],branches)
            for i in review['items']:
                if i['status']!='有答覆待覆核':
                    work.append(i['topic']+' '+i['status']+'（'+i['route']+'）')
                    unresolved[i['topic']]+=1
            work.extend(f for f in review['flags'] if not f.startswith('7B '))
            if not work:work.append(review['status'])
        if not case['needs']:work.append('原始需求待確認')
        if not work:work.append('後續進度待確認')
        todo.append(('到期未配對' not in ''.join(work),label,'  '+label+'　'+'；'.join(dict.fromkeys(work)),case['source'],case['opened']))
    # 本人已把原信移到其他資料夾或刪除＝處理過了：早報不列，日報仍保留。
    # 刪除的信若要恢復列出，拿掉 or case.get('deleted') 即可。
    moved={case['source'] for case in cases.values() if case.get('moved') or case.get('deleted')}
    if metrics is not None:metrics.extend((cnt,[t for t in todo if t[3] not in moved],changes,rates))
    report=[f'{begin}　業務案件日報（台北時間）',
        f"當日寄出　回覆 B {cnt['B']}　轉發及追問 C {cnt['C']}　正式回覆 E {cnt['E']}",
        f"有收件時間的新案 A {cnt['新收原信']}　當日配對內部回信 D {cnt['D']}　提醒紀錄 {cnt['提醒']}　日末待追蹤 {len(todo)} 件",
        f"截至日末有正式寄出證據 {cnt['E已寄']} 件，仍不視為結案。",
        '', '待追蹤案件（到期項目優先）',*([x[2] for x in sorted(todo)] or ['  無可列案件']),
        '', '部門回信',*(['  '+k+'　'+stats(v) for k,v in sorted(departments.items())] or ['  無可核實的部門統計']),
        '待核對需求　'+stats(unresolved),'','草稿與實寄差異']
    report.append(f'可比較 {len(rates)} 封，平均差異 {statistics.mean(rates):.1f}%，中位數 {statistics.median(rates):.1f}%。' if rates else '當日沒有可可靠比對的樣本。')
    report+=['調整項目　'+stats(changes),'','當日往返紀錄',*(details or ['  無可核實的當日往返。']),
        '','僅統計已追蹤的郵件。未配對不表示同仁未回覆。舊信缺收件時間時以最早建稿紀錄列入。','差異率依標準化字元計算，可能受簽名或引文影響。調整標記只供覆核。']
    return '\n'.join(report)

def learn(today,cases,days,history=None):
    cutoff=(today-90*DAY).isoformat()
    end=today.isoformat()
    groups=defaultdict(list);stats_by_team=defaultdict(Counter);miss=Counter()
    for case in cases.values():
        for oid,role,stage,created,sent,mid in case['rows']:
            op=case['ops'].get(oid)
            if not op or not sent or not cutoff<=sent<end:continue
            if role=='C' and mid and (op.get('sentEvidence') or {}).get('internalTo'):
                limit=due(sent,days)
                replies=[r[6] for r in case['branches'][oid] if r[5] and r[6] and r[6]<end]
                if replies:
                    stats_by_team[team(op)]['期限內' if min(replies)<=limit else '逾時才配對']+=1
                elif case['uncertain'].get(oid,'9999')<end:stats_by_team[team(op)]['關聯待確認']+=1
                elif limit<end:stats_by_team[team(op)]['到期未配對']+=1
            comp=op.get('comparison') or {}
            if not op.get('contact') or comp.get('status')!='已比對' or comp.get('lang') not in ('zh','en'):continue
            kind='chase' if op.get('trigger7d') and role=='C' else op['kind']
            key='|'.join([op['contact'],kind,op.get('team') or '',comp['lang']])
            groups[key].append((sent,comp,case['label'].split(' · ')[0],title(op)))
        if case['needs']:
            asked=set();seen=False
            for oid,role,stage,created,sent,mid in case['rows']:
                op=case['ops'].get(oid) or {}
                if role=='C' and sent and cutoff<=sent<end and not op.get('trigger7d') and op.get('asked7b'):
                    seen=True
                    asked.update(i[0] for i in op['asked7b']['items'])
            if seen:miss.update({i['topic'] for i in case['needs']['rows']}-asked-{'成本','售價','其他'})
    prefs={};insights=[];count=0;observations=Counter()
    for k,obs in sorted(groups.items()):
        recent=sorted(obs,key=lambda x:x[0])[-10:]
        count+=len(recent)
        observations.update(t for x in recent for t in x[1].get('tags',[]))
        if len(recent)<3:continue
        ends=Counter(x[1].get('ending') for x in recent)
        best,n=ends.most_common(1)[0]
        allowed=('謝謝。','感謝。') if k.endswith('|zh') else ('Thanks.','Thank you.')
        if best in allowed and n>=3 and n/len(recent)>=.8:prefs[k]=best
        tags=Counter(t for x in recent for t in x[1].get('tags',[]))
        notes=[f'{t} {v}/{len(recent)}' for t,v in tags.most_common() if v>=3]
        if k in prefs:notes.append('採用結尾「'+best+'」')
        if notes:insights.append('  '+'　'.join([recent[-1][2],recent[-1][3],k.split('|')[2],'、'.join(notes)]))
    report=[f'截至 {today-DAY}　近 90 天個人化觀察',f'各來信者、用途、部門與語言取最近 10 筆，共 {count} 筆有效比對，已套用 {len(prefs)} 組結尾偏好。',
            '','需要覆核的習慣與結尾偏好',*(insights or ['  尚未累積足夠的重複樣本。']),
            '','內部轉發與追問的首次配對',*(['  '+k+'　'+stats(v) for k,v in sorted(stats_by_team.items())] or ['  無足夠寄件與配對證據。']),
            '原始需求中，首次轉發文字未見的主題　'+stats(miss),
            '','未配對不代表同仁未回覆。價格、承諾、交期、品號等變動僅供提醒，不套用為新案條件。']
    if history is not None:history.extend((stats_by_team,miss,observations))
    return prefs,'\n'.join(report)
def run(root=ROOT,today=None,repair=None):
    today=today or datetime.now(TZ).date()
    data=json.loads((root/'core/progress.json').read_text('utf-8-sig'))
    start=date.fromisoformat(data['start'][:10])
    days=calendar(root)
    with closing(sqlite3.connect((root/'cases/cases.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=.5)) as c:
        c.execute('BEGIN')
        cases,resolved=load_cases(c,data)
    folder=root/'briefing'
    reports=folder/'daily'
    reports.mkdir(exist_ok=True)
    cursor=folder/'cursor.json'
    prior=json.loads(cursor.read_text('utf8')) if cursor.exists() else {}
    first=date.fromisoformat(prior.get('next',start.isoformat()))
    if repair and repair!=prior.get('repair'):first=min(first,date.fromisoformat(repair[:10]))
    day=max(first,start)
    stop=min(today,day+7*DAY)
    while day<stop:
        save(reports/f'{day}.txt',daily(day,cases,resolved,days))
        day+=DAY
    if day>=today:
        history=[]
        prefs,notes=learn(today,cases,days,history)
        save(folder/'preferences.json',json.dumps(prefs,ensure_ascii=False,indent=2))
        save(folder/'個人化觀察.txt',notes)
        if start<today:
            latest=reports/f'{today-DAY}.txt'
            from briefing.executive import render
            metrics=[]
            save(latest,daily(today-DAY,cases,resolved,days,metrics))
            save(folder/'早報預覽.html',render(today-DAY,metrics,history))
            save(folder/'最新案件日報.txt',latest.read_text('utf8'))
    save(cursor,json.dumps({'next':day.isoformat(),'repair':repair}))
    return dict(next=day.isoformat(),done=day>=today)
if __name__=='__main__':
    try:
        if sys.platform=='win32':
            import ctypes
            k=ctypes.WinDLL('kernel32')
            k.SetPriorityClass.argtypes=(ctypes.c_void_p,ctypes.c_uint32)
            k.SetPriorityClass(-1,0x4000)
        print(json.dumps(run(repair=sys.argv[1] if len(sys.argv)>1 else None)))
    except Exception as e:
        print(type(e).__name__,file=sys.stderr)
        sys.exit(1)
